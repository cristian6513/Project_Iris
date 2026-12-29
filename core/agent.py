"""
IRIS Agent — Main Orchestrator

Coordinates IRIS turns:
    Hermes native wake/voice or typed chat → Think (Hermes)
    → Speak (TTS) → Animate (WebSocket → Face)

This is the main entry point for running IRIS.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import signal
import sys
from pathlib import Path
from collections.abc import Callable
from typing import Any

import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from core.animations import normalize_agent_animation
from core.config import IRISConfig
from core.event_loop import run as run_event_loop
from core.fallback import FallbackEngine
from core.hermes_bridge import HermesBridge
from core.hermes_runtime import keep_unusable_tools_off
from core.hermes_wake import HermesWakeRuntime, read_hermes_wake_settings
from core.memory import IRISMemory
from core.iris_skill_lifecycle import sync_app_builder_to_hermes
from core.request_security import is_loopback_url
from core.runtime_descriptor import get_runtime
from core.personality import PersonalityManager
from core.spoken_reply import ReplyVoice, SpokenPart
from core.stopped_requests import StoppedRequests
from core.workspace_sync import sync_personality_to_workspace
from core.tts import TextToSpeech, audio_seconds
from core.turn_codes import stopped_note, with_note
from core.version import __version__ as IRIS_VERSION
from core.websocket_server import (
    TtsPlayback,
    app,
    audio_clients_connected,
    broadcast_to_face,
    confirms_tts_end,
    current_turn,
    handle_hermes_wake_event,
    local_speech_started_callback,
    mount_static_files,
    prepare_conversational_mic_for_speech,
    send_animation,
    send_emotion,
    send_lip_sync,
    send_speech_end,
    send_speech_start,
    send_status,
    send_subtitle,
    send_tts_audio,
)

logger = logging.getLogger("IRIS")

# Force UTF-8 before Rich wraps the streams; older Windows consoles may
# otherwise crash when status panels contain non-ASCII characters.
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

console = Console()


def _was_answered(response: Any) -> bool:
    """Whether the AI answered this message: a failed or stopped one may not be in its history."""
    if not isinstance(response, dict):
        return False
    turn = response.get("_model_turn")
    if isinstance(turn, dict):
        return turn.get("status") == "completed"
    return "_provider_error" not in response


async def _play_in_window(audio: bytes, visemes: list[dict[str, Any]], spoken_text: str,
                          playback: TtsPlayback | None) -> bool:
    """Send one audio to the window that speaks and wait for its end. False: no window got it."""
    # The first bytes say the type. Edge-TTS / ElevenLabs default to MP3.
    mime = {b"RIFF": "audio/wav", b"OggS": "audio/ogg"}.get(audio[:4], "audio/mpeg")
    try:
        duration = await asyncio.to_thread(audio_seconds, audio)
    except Exception as exc:
        # A decode failure must not block the turn: a generous guess from the
        # byte count instead (Edge-TTS ≈ 24 kbps MP3 ≈ 3 KB/sec).
        duration = max(0.5, len(audio) / 3000.0)
        logger.debug("decode for duration failed: %s", exc)
    return await send_tts_audio({
        "audio":   base64.b64encode(audio).decode("ascii"),
        "mime":    mime,
        "visemes": visemes or [],
        # What she says in it: without word timings (most voices other
        # than Edge) the face takes its vowel shapes from it.
        "text":    spoken_text,
    }, wait_for_end=True, duration_s=duration, **({"playback": playback} if playback is not None else {}))


class IRISAgent:
    """Main orchestrator for IRIS OS."""

    def __init__(self, config: IRISConfig | None = None) -> None:
        get_runtime()  # A supplied invalid descriptor fails before profile work.
        self.config = config or IRISConfig.load()
        self.personality = PersonalityManager(self.config)
        self.personality.load()
        # Keep Hermes workspace identity aligned with the selected IRIS
        # personality. Sync failures should not block boot.
        try:
            sync_personality_to_workspace(self.personality, self.config)
        except Exception as exc:  # pragma: no cover — defensive only
            logger.warning("Hermes workspace sync failed: %s", exc)
        self.memory = IRISMemory(self.config)
        self.bridge = HermesBridge(self.config, personality=self.personality)
        # F01: the bridge reports every turn's model outcome, cancelled ones too.
        self.bridge.on_model_turn = self._publish_model_turn
        self.bridge.on_ai_retry = self._tell_ai_retry
        self.tts = TextToSpeech(self.config)
        self.fallback = FallbackEngine()
        # What the person stopped and the AI has not been told yet.
        self.stopped_requests = StoppedRequests(self.memory)
        self._running = False
        self._session_id = "default"
        self._continuity_active = False
        # Whether the saved conversation was looked up in Hermes (needs Hermes running).
        self._conversation_restored = False
        # The first message and the preparation in the background restore it once between them.
        self._restore_lock = asyncio.Lock()
        self._engine_preparation: asyncio.Task | None = None
        self._tools_check: asyncio.Task | None = None
        self.app_builder_ready = False
        # Background request that makes open Hermes conversations see an updated iris-os skill.
        self._skill_prompt_refresh: asyncio.Task | None = None
        # Serialises ALL TTS playback so voice, subtitles, animation,
        # and lip-sync stay ordered even when websocket turns overlap.
        self._speak_lock = asyncio.Lock()
        # Fase 3 — interrupt-while-speaking. We track the asyncio task
        # currently driving an end-to-end turn (think → respond) so a
        # barge-in from the face can cancel it. Set by both the voice
        # loop in `run()` and by `_handle_user_text` in
        # websocket_server. ``None`` between turns; never holds more
        # than one task because turns are serialised through
        # _speak_lock.
        self._current_turn_task: asyncio.Task[Any] | None = None
        # Serialises writes/reads to ``_current_turn_task``. Both the
        # voice loop (run()) and the chat handler in websocket_server
        # mutate this pointer, and ``interrupt()`` reads + cancels it
        # from yet another task. Without the lock there was a tiny
        # window where two handlers could overwrite the field
        # concurrently (or interrupt could cancel a stale reference
        # whose owner had just cleared it).
        self._turn_lock = asyncio.Lock()
        # End-to-end queue for think → persistence → speech. The pointer lock
        # above only protects cancellation metadata; it does not serialize two
        # simultaneous WebSocket/wake turns by itself.
        self._conversation_lock = asyncio.Lock()

    async def initialize(self) -> None:
        """Initialize all subsystems."""
        p = self.personality.personality
        console.print(Panel(
            Text.assemble(
                (f"{p.emoji}  {p.name} Robot v{IRIS_VERSION}\n", "bold gold1"),
                (f"   {p.backstory.replace('{name}', p.name)[:60]}...\n\n", "italic cyan"),
                ("   Initializing subsystems...", "dim"),
            ),
            border_style="gold1",
            title=f"[bold white]Project {p.name}[/]",
            subtitle=f"[dim]{p.emoji} {self.config.personality_template}[/]",
        ))
        console.print(f"  ✅ Personality: {p.name} {p.emoji}", style="green")

        # Initialize all modules
        await self.memory.initialize()
        console.print("  ✅ Memory system ready", style="green")

        await self._sync_iris_skill()
        if is_loopback_url(self.config.hermes_url):
            try:
                builder = await asyncio.to_thread(sync_app_builder_to_hermes)
                self.app_builder_ready = builder["ok"]
                if builder["status"] == "conflict":
                    logger.warning("%s", builder["detail"])
            except (OSError, ValueError) as exc:
                logger.warning("No se pudo sincronizar la skill de creación de apps: %s", exc)
        await self.bridge.initialize()
        if self.bridge.is_available:
            console.print("  ✅ Hermes connected", style="green")
        else:
            console.print("  ⚠️  Hermes offline — fallback mode", style="yellow")

        if await self._restore_conversation():
            console.print("  ✅ Continuity session restored", style="green")

        await self.tts.initialize()
        console.print(f"  ✅ Text-to-Speech ready ({self.config.tts_provider})", style="green")

        # Wake-word detection is owned by Hermes Agent. IRIS never opens a
        # parallel detector or microphone stream during boot.
        from core.hermes_wake import read_hermes_wake_settings
        try:
            native_wake = read_hermes_wake_settings()
        except ValueError as exc:
            native_wake = {"enabled": False, "phrase": "config inválida"}
            logger.warning("Hermes wake config is invalid: %s", exc)
        console.print(
            f"  {'✅' if native_wake['enabled'] else '➖'} Hermes wake word: "
            f"{'ON' if native_wake['enabled'] else 'OFF'} ({native_wake['phrase']})",
            style="green" if native_wake["enabled"] else "dim",
        )

        # Vision Assistant never opens a camera from Core. The visible Face or
        # Companion surface owns the single local stream and publishes only
        # derived presence signals after explicit opt-in.
        console.print(
            f"  {'✅' if self.config.vision_assistant_enabled else '➖'} Vision Assistant: "
            f"{'ON' if self.config.vision_assistant_enabled else 'OFF'} (local surface)",
            style="green" if self.config.vision_assistant_enabled else "dim",
        )

        # Mount static files for the face UI
        project_root = Path(__file__).parent.parent
        face_dir = project_root / "face"
        mount_static_files(face_dir)

        console.print()
        console.print(
            Panel(
                f"[bold gold1]{self.personality.get_greeting()}[/]\n\n"
                f"  {p.emoji} Character: {p.name}\n"
                f"  🧠 Brain: {'Hermes' if self.bridge.is_available else 'Offline'}\n"
                f"  👂 Hermes wake word: {'ON' if native_wake['enabled'] else 'OFF'}\n"
                f"  🔊 TTS: {self.config.tts_provider}\n"
                f"  📷 Vision: {'ON' if self.config.vision_assistant_enabled else 'OFF'}\n"
                f"  🎭 Avatar: http://localhost:{self.config.websocket_port}/face/\n",
                border_style="gold1",
                title=f"[bold white]{p.name} Online[/]",
            )
        )

    async def _sync_iris_skill(self) -> dict[str, Any]:
        """Bring the iris-os skill in the local Hermes profile up to this IRIS OS version.

        Turn contexts name its scripts by the installed copy (``installed_iris_skill_dir``), so
        an old copy left after an update without the wizard sent the model to scripts that were
        not there. Same policy as the wizard (``core.iris_skill_lifecycle``). When the skill
        changed, open Hermes conversations are asked, in the background, to rebuild their stored
        prompt so they list it; the gateway keeps running.
        """
        from core import iris_skill_lifecycle as skills

        if not is_loopback_url(self.config.hermes_url):
            result = {"ok": True, "status": "remote",
                      "detail": "El motor de IA es remoto; su skill se instala en ese equipo."}
            skills.record_start_sync(result)
            return result
        result = await asyncio.to_thread(skills.sync_iris_skill_at_start)
        status = str(result.get("status") or "")
        if status in {"installed", "current", "skipped"}:
            logger.info("iris-os skill in the Hermes profile: %s", status)
        else:
            logger.warning("iris-os skill in the Hermes profile: %s (%s)", status, result.get("detail"))
        console.print(
            f"  {'✅' if result.get('ok') else '⚠️ '} IRIS OS skill: {status}",
            style="green" if result.get("ok") else "yellow",
        )
        if status == "installed":
            self._skill_prompt_refresh = asyncio.create_task(
                self._refresh_hermes_prompts(), name="Iris-skill-prompt-refresh",
            )
        return result

    async def _refresh_hermes_prompts(self) -> None:
        from core import iris_skill_lifecycle as skills

        try:
            answer = await asyncio.to_thread(skills.request_prompt_refresh)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the next new conversation lists the skill anyway
            logger.info("Hermes prompt refresh after the iris-os update failed: %s", type(exc).__name__)
            return
        logger.info("Hermes prompt refresh after the iris-os update: %s", answer.get("status"))

    async def _restore_conversation(self) -> bool:
        """Point the bridge at the conversation Iris was in; True when a saved one was restored.

        Continuity Center stores only the selected Hermes session pointer, never a parallel
        transcript. It is restored only when Hermes confirms the session still exists, and
        Hermes also says when that conversation last spoke, so the first turn of a new day
        starts a new session (``core.conversation_days``). Without Hermes, or if it does not
        answer, nothing is decided: ``prepare_engine`` or the first turn that reaches it restores.
        """
        saved_session_id = await self.memory.get_preference("continuity.active_session_id", "")
        if not self.bridge.is_available:
            if saved_session_id:
                self._session_id = saved_session_id  # the chat opens meanwhile, with what was said there
            return False
        if saved_session_id:
            restored = await self.bridge.restore_session(saved_session_id)
            if restored:
                self._session_id = self.bridge.session_id
                self._continuity_active = True
                self._conversation_restored = True
                return True
            if restored is None:
                return False
            if self.bridge.is_available:
                await self.memory.save_preference("continuity.active_session_id", "")
                logger.info("Saved Continuity session no longer exists in Hermes")
            if self._session_id == saved_session_id:
                self._session_id = "default"
        await self.bridge.learn_activity()
        self._conversation_restored = True
        return False

    async def _restore_once(self) -> None:
        """Hermes was not up when Core started: restore now, unless Wake or Continuity already
        chose a conversation since."""
        async with getattr(self, "_restore_lock", None) or contextlib.nullcontext():
            if self._conversation_restored:
                return
            if self.bridge.conversation_context["generation"]:
                self._conversation_restored = True
            else:
                await self._restore_conversation()

    def prepare_tools(self) -> None:
        """The engine IRIS started is still opening: verify the chat's tools meanwhile, on its files.

        Its answer is remembered by the content of those files, so the turn's own check finds it done.
        """
        async def verify() -> None:
            await asyncio.to_thread(keep_unusable_tools_off, self.bridge.active_profile)

        if self._tools_check is None:
            self._tools_check = asyncio.create_task(verify(), name="Iris-tools-check")

    def prepare_engine(self) -> None:
        """The AI engine answers: get ready in the background so the first message does not wait."""
        if self._engine_preparation is None or self._engine_preparation.done():
            self._engine_preparation = asyncio.create_task(self._prepare_engine(), name="Iris-engine-preparation")

    async def _prepare_engine(self) -> None:
        try:
            if not (self.bridge.is_available or await self.bridge.reconnect()):
                return
            if not self._conversation_restored:
                await self._restore_once()
            await self.bridge.warm_up()
            # The windows ask for the model list again, which keeps a new engine busy for seconds: a
            # message that was waiting goes first.
            while self._current_turn_task is not None and not self._current_turn_task.done():
                await asyncio.sleep(0.25)
            await broadcast_to_face("model_selection_changed", {"session_id": self.bridge.session_id})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the first message does it itself, as before
            logger.warning("The AI engine was not prepared in advance: %s", type(exc).__name__)

    async def _start_day_conversation(self) -> None:
        """A new day's first turn goes to a new Hermes session; yesterday's stays saved.

        The pointer is saved before the turn is sent, like a Wake session, so a restart the
        same day continues today's conversation.
        """
        new_session_id = self.bridge.start_day_session()
        if not new_session_id:
            return
        self._session_id = new_session_id
        self._continuity_active = True
        try:
            await self.memory.save_preference("continuity.active_session_id", new_session_id)
        except Exception as exc:
            logger.warning("Could not persist today's conversation: %s", exc)

    async def run(self) -> None:
        """Keep the agent alive; chat and native Hermes wake events drive turns."""
        self._running = True

        # Speak greeting — pulls from PersonalityManager so renaming
        # the assistant in the wizard / config propagates here without
        # editing code. Falls back to a generic line if the personality
        # template ever returns empty.
        greeting = (
            self.personality.get_greeting().strip()
            or f"¡Hola! Soy {self.personality.personality.name}."
        )
        await self._respond({
            "texto_hablado": greeting,
            "emocion": "feliz",
            "animacion_virtual": "saludar_feliz",
        })

        while self._running:
            await asyncio.sleep(0.5)

    async def _think(
        self,
        user_text: str,
        images: list[str] | None = None,
        reasoning_effort: str | None = None,
        *,
        snapshot: dict[str, Any] | None = None,
        turn_context: str = "",
        turn_note: str = "",
        asked: str | None = None,
    ) -> dict[str, Any]:
        """Send user input to Hermes and get IRIS's response.

        ``images`` (Fase 2.C) is an optional list of data-URL strings
        (``data:image/png;base64,…``). When non-empty they're forwarded
        to ``bridge.send_message`` which builds a multimodal payload.
        Voice turns never set this; chat input from the side panel
        does when the user dropped an image onto the avatar.

        ``reasoning_effort`` (per-turn override) maps to Hermes' negotiated
        ``model_options.reasoning`` contract. Accepts ``'none' | 'low' |
        'medium' | 'high'``. When ``None`` (voice turns), or when an older
        Hermes lacks that capability, Hermes uses the persisted
        ``agent.reasoning_effort`` from its config. Modern runtimes can thus
        disable reasoning just for multimodal turns on models that cannot
        combine reasoning and image input.

        ``turn_note``: this turn's one-time codes (core.turn_codes), added after
        the user's words in the message Hermes receives, and only there: never in
        the text a vision model reads, nor in IRIS' memory or chat.

        ``asked``: the request itself when ``user_text`` carries more than it, or ""
        when its words are not to be kept. If the person stops it, the next message
        that reaches the engine says so with them (core.stopped_requests).
        """
        if asked is None:
            asked = user_text

        # Inject user-emotion context from the face layer's
        # EmotionClassifier (websocket_server.py stashes the most
        # recent snapshot on `app.state.user_emotion`). We only fold
        # in confident, fresh snapshots — stale or low-confidence
        # readings would lie to the LLM about how the user feels.
        emotion_ctx = self._build_emotion_context()
        if emotion_ctx:
            logger.info("🎭 Emotion context: %s", emotion_ctx)

        # Compose the side-channel context. `memory_summary` is the
        # bridge's catch-all "non-message context" param — it ends up
        # appended to the system prompt, not as a chat turn.
        # V0/V1 Vision Assistant never starts a turn or injects observation
        # text automatically. Existing explicit emotion context remains a
        # separate, camera-owner-only feature.
        # ``turn_context``: this local turn's one-time offers, to ask for a photo
        # or a screen capture (core.visual_requests) and to leave a task working
        # in the background (core.background_tasks); system prompt only.
        side_ctx = "\n\n".join(filter(None, [emotion_ctx, turn_context]))
        screen_unavailable =bool(snapshot and snapshot.get("source") == "screen" and "unavailable" in snapshot)
        if screen_unavailable:
            from core.screen_snapshot import no_image_context

            side_ctx = "\n\n".join(filter(None, [side_ctx, no_image_context(snapshot["unavailable"])]))
            images = None

        # Reconnect first, then route images once, then send once: a turn that
        # reconnected used to send its images straight to the chat, skipping
        # the vision model and a photo's authorised destination (Codex F02/F03
        # review, R01). Without Hermes no image goes anywhere.
        available = self.bridge.is_available or await self.bridge.reconnect()
        if screen_unavailable and snapshot.get("route_token") is not None:
            if self.bridge.route_context()["token"] != snapshot["route_token"]:
                raise asyncio.CancelledError()  # don't move the original question to another profile
        if not available:
            return self.fallback.process(user_text)
        if not getattr(self, "_conversation_restored", True):
            await self._restore_once()
        await self._start_day_conversation()
        if images:
            prepared = await self._route_turn_images(user_text, images, snapshot=snapshot)
            if "reply" in prepared:
                return prepared["reply"]
            user_text, images = prepared["text"], prepared["images"]
        # After a new day's conversation was opened: what was stopped belongs to one conversation.
        stopped = getattr(self, "stopped_requests", None)
        sent = await stopped.begin(self.bridge.session_id, asked) if stopped is not None else None
        if sent is not None:
            turn_note = "\n\n".join(filter(None, [stopped_note(sent.earlier), turn_note]))
        user_text = with_note(user_text, turn_note)

        # NO context injection here. We rely on Hermes's stable session (the
        # `user` field in claw_bridge consolidates every call into ONE Hermes
        # session) — which means the agent runner already remembers the prior
        # turns and prepends them to the prompt itself as "[Chat messages since
        # your last reply - for context]". If we ALSO sent
        # memory.get_context_window() in the `messages` array, the same turns
        # would travel twice: that was the 16k+ input-token bloat the user kept
        # seeing. Memory still records every turn locally; it is just not
        # replayed at the Hermes call site, nor on reconnect.
        answered = False
        try:
            response = await self.bridge.send_message(
                user_text,
                memory_summary=side_ctx,
                images=images,
                reasoning_effort=reasoning_effort,
                progress_callback=self._on_tool_progress,
            )
            answered = _was_answered(response)
        finally:
            told = stopped.finish(sent, answered=answered) if sent is not None else False
        if told:
            await stopped.save()

        # F01: the bridge already published this turn's model outcome
        # (``_publish_model_turn``); it does not belong in IRIS' reply.
        if isinstance(response, dict):
            response.pop("_model_turn", None)

        # Hermes may rotate a durable session during context compression. Keep
        # IRIS' local scope and persisted pointer on the effective id returned
        # in X-Hermes-Session-Id instead of resurrecting the parent on restart.
        if self._continuity_active and self.bridge.session_id != self._session_id:
            self._session_id = self.bridge.session_id
            try:
                await self.memory.save_preference(
                    "continuity.active_session_id",
                    self._session_id,
                )
            except Exception as exc:
                logger.warning("Could not persist rotated Continuity session: %s", exc)

        return response

    async def _route_turn_images(
        self, user_text: str, images: list[str], *, snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """F02: the profile's vision setting decides how images reach Hermes.

        With the automatic setting they travel with the turn, as before. With
        an explicit vision model the images go to that model first and the
        chat turn carries its description: Hermes' API server would otherwise
        hand them to a chat model that reads images (``core.vision_model``).
        A camera photo taken on request (F03b, ``snapshot``) always goes to the
        vision route the user was shown, and only there. The conversation's
        chat model (F01) is unchanged either way.
        """
        from core import vision_model

        route = self.bridge.route_context()
        home = vision_model.profile_home(route["profile"])
        if snapshot is None:
            settings = await asyncio.to_thread(vision_model.read_configured, home)
            if vision_model.image_route(settings) == "chat":
                return {"text": user_text, "images": images}
            prompt = vision_model.ATTACHMENT_PROMPT.format(question=(user_text or "sin texto")[:500])
            expected = None
        else:
            from core.vision_snapshot import OUTCOMES, SNAPSHOT_PROMPT

            if snapshot.get("source") == "screen":
                from core.screen_snapshot import OUTCOMES, SNAPSHOT_PROMPT

            # The permission may have been revoked since the photo was taken:
            # checked again right before the photo leaves (Codex review, R04).
            authorized = snapshot.get("authorized")
            if callable(authorized) and not await authorized():
                return {"reply": {"texto_hablado": OUTCOMES["permission_denied"], "emocion": "neutral",
                                  "animacion_virtual": "pensar"}}
            prompt = SNAPSHOT_PROMPT.format(question=(user_text or "¿qué ves?")[:300])
            expected = snapshot["destination"]
        try:
            on_analysis = snapshot.get("on_analysis") if snapshot is not None else None
            if callable(on_analysis):
                await on_analysis()
                if callable(snapshot.get("authorized")) and not await snapshot["authorized"]():
                    raise asyncio.CancelledError()
            result = await vision_model.analyze(home, images, prompt, expected=expected)
        except vision_model.VisionModelError as exc:
            vision_model.record_analysis(route["profile"], {"ok": False, "code": exc.code, **exc.route})
            return {"reply": {
                "texto_hablado": f"No pude analizar la imagen. {exc.message}",
                "emocion": "triste",
                "animacion_virtual": "pensar",
            }}
        vision_model.record_analysis(route["profile"], {"ok": True, **result["route"]})
        if self.bridge.route_context()["token"] != route["token"]:
            # Wake or Continuity switched the conversation meanwhile: the
            # description belongs to a turn that is no longer the active one.
            return {"reply": {
                "texto_hablado": "La conversación cambió mientras analizaba la imagen; no envié la descripción.",
                "emocion": "neutral",
                "animacion_virtual": "pensar",
            }}
        describe = vision_model.describe_snapshot_for_chat if snapshot is not None else vision_model.describe_for_chat
        if snapshot is not None and snapshot.get("source") == "screen":
            return {"text": describe(user_text, result["analyses"], result["route"], source="screen"), "images": None}
        return {"text": describe(user_text, result["analyses"], result["route"]), "images": None}

    def _build_emotion_context(self) -> str:
        """Read the last user-emotion snapshot from app.state and turn
        it into a one-line natural-language hint the LLM can act on.

        We only emit a hint when:
          - There IS a snapshot (camera was on at some point).
          - It's fresh (<5s old; the user might have moved or stopped
            looking at the camera since).
          - We're confident (>0.4); confidence is computed by the
            classifier as the gap between top class and runner-up.

        The hint is short on purpose — verbose state floods the
        system prompt and biases responses unnaturally."""
        import time as _time
        from core.websocket_server import app as _ws_app

        emo = getattr(_ws_app.state, "user_emotion", None)
        if not emo:
            return ""

        age = _time.time() - emo.get("timestamp", 0)
        if age > 5.0:
            return ""
        if emo.get("confidence", 0.0) < 0.4:
            return ""
        if emo.get("label") == "neutral":
            return ""  # no actionable signal

        # Spanish hint to match IRIS's primary language. Intensity gate
        # at 0.3 keeps "happy" from being announced for a polite micro-
        # smile; only meaningful affect bleeds into the prompt.
        intensity = emo.get("intensity", 0.0)
        if intensity < 0.3:
            return ""
        label_es = {
            "happy":     "alegre",
            "sad":       "triste",
            "surprised": "sorprendido",
            "angry":     "molesto",
            "fearful":   "ansioso",
            "disgusted": "incómodo",
            "confused":  "confundido",
        }.get(emo["label"], emo["label"])
        descriptor = "muy" if intensity > 0.7 else "ligeramente" if intensity < 0.5 else ""
        descriptor = (descriptor + " ") if descriptor else ""
        return f"[Contexto: el usuario se ve {descriptor}{label_es}.]"

    async def _respond(self, response: dict[str, Any], *,
                       still_relevant: Callable[[], bool] | None = None) -> bool:
        """Process IRIS's response: TTS + avatar animation.

        Event ordering is critical. The previous version emitted
        `speech_start` BEFORE `tts.speak()` returned — and TTS can
        take 1-3 s to generate audio (longer for NeuTTS first call,
        ~500 ms for Edge-TTS). That meant:
          • The speech-animator started body micro-motion 1-3 s
            before the avatar was making any sound.
          • Subtitles appeared while IRIS was visibly silent.
          • The chat bubble showed the line several seconds early.

        New order (held inside `_speak_lock` so overlapping websocket
        turns are serialised cleanly instead of interleaving audio):
          1. emotion + animation + scene_action — visual setup that
             can land BEFORE audio (face changes, scene lighting,
             clip starts) without looking weird.
          2. tts.speak() — blocking generation (1-3 s). A long reply only
             waits for its first part (core/spoken_reply.py).
          3. ONLY NOW: speech_start (triggers animator), subtitle,
             lip_sync — all events that should be in lock-step with
             actual audio playback.
          4. tts.play_audio() — blocks until done; then the other parts.
          5. speech_end.

        Delegation is fired AFTER the lock is released so the heavy
        sub-agent work overlaps the next idle window instead of
        blocking the speaker.

        Result: animator + subtitle + lipsync all start within ~1
        frame of audio onset. Visually feels in sync.

        ``still_relevant`` (a background task's presentation) is checked after
        the audio is generated, before any text or sound leaves: if it no longer
        holds, nothing is emitted and False is returned (Codex B01).
        """
        spoken_text = response.get("texto_hablado", "")
        emotion = response.get("emocion", "neutral")
        # Provider JSON is untrusted even when it parses correctly.  Resolve
        # legacy names and reject invented/non-string clip ids before they
        # reach either avatar surface; both then receive the same canonical
        # animation event and an invalid value degrades visibly to idle.
        animation = normalize_agent_animation(response.get("animacion_virtual", "idle"))
        # TODO: futuro — `accion_escena` (avatar caminando/interactuando
        # con el cuarto 3D). Pendiente hasta que las animaciones del
        # walk-cycle se vean naturales. Por ahora la cámara queda fija.
        # escena = response.get("accion_escena", "ninguna")

        # Spoken text is optional, but IRIS no longer owns sub-agent
        # delegation fields. Hermes handles advanced delegation and
        # scheduled work inside its own runtime.
        if spoken_text:
            await prepare_conversational_mic_for_speech()
            console.print(f"[gold1]IRIS ({emotion}): {spoken_text}[/]")
            async with self._speak_lock, ReplyVoice(self.tts, in_parts=confirms_tts_end()) as voice:
                # Phase 1 — visual setup (can happen during TTS generation).
                await send_emotion(emotion)
                # Scene action paused — reactivate when the 3D walk-cycle
                # animations are natural enough to ship. The scene-action
                # transport remains available in the server;
                # uncomment + restore the `escena` extraction above.
                # if escena and escena != "ninguna":
                #     await send_scene_action(escena)

                # Phase 2 — generate audio (blocks 0.5-3 s depending on TTS
                # provider). The avatar's face/scene changes from phase 1
                # are already visible by the time the audio is ready, which
                # gives the user a moment to read the upcoming intent.
                # FIX T3 — propagate emotion to the TTS layer so engines
                # that emit emotion tags (Fish Speech today; future
                # extensions tomorrow) actually receive it. Backwards-
                # compatible: speak() still accepts the single-arg form.
                audio_bytes, viseme_data = await voice.first(spoken_text, emotion)
                if still_relevant is not None and not still_relevant():
                    return False  # the conversation or the window changed while it was generated

                # Phase 3 — audio-synced events. These all need to fire
                # immediately before play_audio() blocks so the front-end
                # state changes match the moment sound hits the speakers.
                # Three-field payload (matches the JSON contract); when
                # accion_escena gets reactivated (TODO: futuro), restore
                # it in the kwargs here.
                # Trigger animation after TTS generation so AI-selected
                # poses start in sync with IRIS's spoken response.
                await send_animation(animation)
                await send_speech_start(
                    spoken_text,
                    emotion,
                    animation=animation,
                )
                await send_subtitle(spoken_text)

                # Phase 4 — audio delivery. Decide once per turn whether
                # one registered audio surface or the server
                # (sounddevice) owns playback:
                #
                #   • At least one audio-capable surface connected → send
                #     the bytes to exactly one owner via `tts_audio`. The
                #     other avatar surfaces receive visemes without bytes.
                #     The owner plays them and
                #     anchors viseme timing to the audio element's
                #     `onplaying` event, killing the legacy ~100-400 ms
                #     lip-sync drift AND making IRIS audible on
                #     phone / LAN devices for the first time.
                #
                #   • No face client connected → fall back to
                #     server-side sounddevice playback (headless / voice
                #     -only mode still works). Visemes are sent via the
                #     classic `lip_sync` event since no browser is
                #     animating a mouth anyway.
                #
                # Doing BOTH would produce double audio on the host
                # machine (WebView/browser + speakers), so we gate strictly
                # on registered capabilities and verify delivery.
                has_audio_surface = audio_clients_connected() > 0
                # FIX T2 sentinel — `b"FALLBACK_FAILED"` means every TTS
                # provider in the fallback chain refused / errored.
                # Treat as no audio: visemes still ride.
                real_audio = audio_bytes and audio_bytes != b"FALLBACK_FAILED"

                # When the browser owns playback, we need to KNOW how long
                # the audio will play so the server doesn't fire
                # `speech_end` before the user hears IRIS finish. Without
                # this delay, the face's speech_end handler stops the
                # subtitle, halts body animation, and locks the final
                # emotion BEFORE the audio element has even started
                # emitting samples — IRIS's mouth visibly finishes a
                # second before her voice does.
                play_on_host = bool(real_audio)
                window = TtsPlayback() if voice.parts is not None else None
                if has_audio_surface and real_audio:
                    delivered = await _play_in_window(
                        audio_bytes, viseme_data, voice.text or spoken_text, window)
                    play_on_host = not delivered
                    if play_on_host:
                        # The selected owner disconnected during send. Do not
                        # lose the utterance: keep any remaining renderer's
                        # mouth moving and fall back to host speakers.
                        if viseme_data:
                            await send_lip_sync(viseme_data)
                elif has_audio_surface and viseme_data:
                    # No audio (fallback exhausted) but we still have
                    # word boundaries — keep the mouth alive in sync
                    # with the subtitle so the avatar reads "muted but
                    # talking" instead of "frozen". Estimate duration
                    # from the last viseme's start+duration so the
                    # subtitle doesn't vanish before the mouth finishes.
                    last = viseme_data[-1] if viseme_data else None
                    silent_duration = (
                        (last.get("time", 0.0) + last.get("duration", 0.25))
                        if isinstance(last, dict) else 0.0
                    )
                    delivered = await send_tts_audio({
                        "audio":   "",
                        "mime":    "audio/mpeg",
                        "visemes": viseme_data,
                    })
                    if not delivered:
                        await send_lip_sync(viseme_data)
                    if silent_duration > 0 and delivered:
                        await asyncio.sleep(silent_duration)
                elif not has_audio_surface:
                    # Headless / voice-only path: server speakers + the
                    # legacy `lip_sync` event (no browser to render
                    # anyway, but keep the contract for any other
                    # listener — debug tooling, future logging).
                    if viseme_data:
                        await send_lip_sync(viseme_data)

                host_audio_failed = False
                if play_on_host:
                    on_started = local_speech_started_callback()
                    options = {"on_started": on_started} if on_started is not None else {}
                    host_audio_failed = await self.tts.play_audio(audio_bytes, **options) is False

                # The rest of a long reply sounds where it began: never in another
                # window or in the speakers because that one was closed.
                async def play(part: SpokenPart) -> bool:
                    nonlocal host_audio_failed
                    if not play_on_host:
                        return await _play_in_window(part.audio, part.visemes, part.text, window) and window.ended
                    host_audio_failed = await self.tts.play_audio(part.audio) is False
                    return not host_audio_failed

                if real_audio and not host_audio_failed and (play_on_host or window is None or window.ended):
                    await voice.rest(play)

                # Phase 5 — close the loop.
                await send_speech_end()
                await send_status("idle")
                if audio_bytes == b"FALLBACK_FAILED":
                    # Silence alone reads as a broken speaker. The reply is already on screen.
                    reason = getattr(self.tts, "last_failure", "")
                    await broadcast_to_face("voice_unavailable", {
                        "message": f"Iris no pudo hablar. {reason} Revisa la voz en Configuración.".replace("  ", " "),
                        # The window then shows «Usar la voz de Windows»: the person decides.
                        **({"offer": "windows_voice"} if getattr(self.tts, "offers_windows_voice", False) else {}),
                    })
                elif host_audio_failed:
                    await broadcast_to_face("voice_unavailable", {
                        "message": "Iris generó la voz, pero no se pudo reproducir. "
                                   "Revisa la salida de audio.",
                        "code": "audio_playback_failed",
                    })
                elif voice.cut_short:
                    await broadcast_to_face("voice_unavailable", {
                        "message": f"Iris no pudo terminar de hablar. {voice.parts.failure} La respuesta "
                                   "completa está en el chat.".replace("  ", " "),
                        **({"offer": "windows_voice"} if getattr(self.tts, "offers_windows_voice", False) else {}),
                    })
        return True

    def _publish_model_turn(self, outcome: dict[str, Any]) -> None:
        """Broadcast what Hermes confirmed, refused or cancelled for a turn's model.

        Called by the bridge when the turn ends, before a cancellation
        propagates, so a barge-in never leaves the previous result showing.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(broadcast_to_face("model_turn", dict(outcome)))

    async def _tell_ai_retry(self, message: str) -> None:
        """The AI service failed and the engine is trying again: the windows say so meanwhile."""
        await broadcast_to_face("ai_retry", {"turn": current_turn.get(), "message": message})

    def _on_tool_progress(self, event: dict[str, Any]) -> None:
        """Forward Hermes' ``tool.progress`` SSE events to the face WS.

        Quick Win #1 — Hermes emits these every time a tool starts /
        progresses / finishes inside a chat completion. The face uses
        them to show "🔧 buscando en internet…" so the avatar isn't
        silent while the LLM does long work. We pluck the most useful
        fields and ship them as a ``tool_progress`` WebSocket event.

        Synchronous on purpose — the bridge calls us inline from the
        SSE-reading loop, so awaiting here would deadlock the stream.
        We schedule the broadcast with ``asyncio.create_task`` so the
        bridge can keep reading.

        Defensive: if the running loop is closed (IRIS shutting
        down) or no clients are connected, the broadcast helper
        no-ops — never let a UX hint kill the chat path.
        """
        try:
            payload = {
                # Tool name (e.g. "web_extract", "terminal"). Falls
                # back to the SSE event/object so unknown event shapes
                # still render as something useful in the UI.
                "tool": (
                    event.get("tool")
                    or event.get("name")
                    or event.get("function_name")
                    or event.get("event")
                    or event.get("object")
                    or "tool"
                ),
                # Hermes' chat-completions SSE uses "running" /
                # "completed"; the runs API uses event names such as
                # "tool.started" / "tool.completed".
                "status": (
                    event.get("status")
                    or event.get("state")
                    or event.get("event")
                    or "running"
                ),
                # Human-readable hint: URL, command, primary arg preview,
                # or Hermes' own label from the progress payload.
                "detail": (
                    event.get("detail")
                    or event.get("message")
                    or event.get("preview")
                    or event.get("label")
                    or ""
                ),
                "toolCallId": event.get("toolCallId") or event.get("tool_call_id"),
                "duration": event.get("duration"),
                # None outside a user's turn: a background result being presented.
                "turn": current_turn.get(),
            }
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(broadcast_to_face("tool_progress", payload))
        except Exception as exc:
            logger.debug("_on_tool_progress dropped event: %s", exc)

    async def interrupt(
        self, *, reason: str = "user_speech", expected_turn: asyncio.Task[Any] | None = None,
    ) -> None:
        """Halt the current turn — Fase 3 (barge-in support).

        Called when the user starts speaking while IRIS is still
        talking (or still thinking). Three things happen, in this
        order, because the order matters:

          1. ``tts.stop()`` — interrupt sounddevice playback first
             so the user stops hearing IRIS's voice within ~50ms.
             Without this step the rest is invisible: whatever audio
             buffer is already in PortAudio keeps draining.
          2. Cancel the in-flight turn task. This also propagates
             into ``bridge.send_message`` if the LLM hasn't responded
             yet, so a delayed reply doesn't suddenly start speaking
             over the user 30 seconds later. Cancellation propagates
             via ``asyncio.CancelledError`` which the WS handler
             catches as a clean exit.
          3. Mark the partial turn in Hermes's session memory so
             the next time IRIS talks she knows the previous reply
             was cut short. Without this annotation the next user
             message would land in Hermes's session immediately
             after IRIS's incomplete turn, and the LLM has no way
             to tell the speech ended on the listener's terms vs
             her own.

        A provider comparison supplies the task it observed before waiting
        for configuration. A newer turn must never receive that interrupt.
        """
        # Keep the next turn from registering until this run has received Stop
        # and its speech state is cleared. The bridge bounds its HTTP request.
        async with self._turn_lock:
            turn = self._current_turn_task
            if expected_turn is not None and (
                turn is not expected_turn or expected_turn.done() or expected_turn.cancelling()
            ):
                return
            logger.info("⏹  Interrupt: %s", reason)
            try:
                await self.tts.stop()
            except Exception as exc:
                logger.debug("tts.stop() during interrupt: %s", exc)
            stopped = getattr(self, "stopped_requests", None) if reason == "barge_in" else None
            if stopped is not None:
                stopped.stop()  # before the cancellation ends the request
            if turn is not None and not turn.done():
                turn.cancel()
            try:
                await self.bridge.stop_current_run()
            except Exception as exc:
                logger.debug("bridge.stop_current_run during interrupt: %s", exc)
            try:
                await send_speech_end()
                await send_status("idle")
            except Exception as exc:
                logger.debug("face cleanup during interrupt: %s", exc)
            if stopped is not None:
                await stopped.save()

        # 4. Annotate memory so Hermes's session reflects reality.
        try:
            await self.memory.remember(
                "system",
                f"[IRIS fue interrumpida por el usuario — {reason}]",
                session_id=self._session_id,
            )
        except Exception as exc:
            logger.debug("memory annotation during interrupt: %s", exc)

    async def shutdown(self) -> None:
        """Graceful shutdown."""
        console.print("\n[yellow]Shutting down IRIS...[/]")
        self._running = False
        from core.websocket_server import _app_extensions
        await _app_extensions.close()
        if self._engine_preparation is not None:
            self._engine_preparation.cancel()
        await self.bridge.close()
        await self.tts.close()  # stops isolated extra workers (A08.5)
        await self.memory.close()
        console.print("[green]Goodbye! ⚔️[/]")


# Legacy extension alias.
AliceAgent = IRISAgent


def _install_proactor_noise_filter() -> None:
    """Silence the harmless `ConnectionResetError` flood from the
    Windows ProactorEventLoop.

    When a browser tab refreshes, navigates away, or a phone drops off
    the LAN, the OS forcibly closes the TCP socket. asyncio's
    ``_ProactorBasePipeTransport._call_connection_lost`` then tries a
    polite ``socket.shutdown(SHUT_RDWR)`` on the already-dead handle,
    Windows answers with ``WinError 10054`` ("Se ha forzado la
    interrupción de una conexión existente por el host remoto"), and
    the default loop exception handler prints the full traceback.
    The connection had already ended cleanly from our point of view —
    websocket_server logs ``🔌 Face layer disconnected`` exactly once
    and the clients reconnect a second later. The traceback is pure
    noise that scared more than one user.

    We install an exception handler that swallows ConnectionResetError
    *only* when it originates from a ProactorBasePipeTransport's
    cleanup path. Everything else is forwarded to the default handler
    so genuine bugs still surface.

    On non-Windows event loops this is a no-op.
    """
    import asyncio
    import sys
    if sys.platform != "win32":
        return

    default_handler = None

    def _filter(loop, context):
        exc = context.get("exception")
        # The traceback shows it comes from
        # `_ProactorBasePipeTransport._call_connection_lost`; we don't
        # have the original frame here, but the combination of
        # ConnectionResetError + WinError 10054 inside a "callback"
        # context is unique enough that filtering on those is safe.
        if isinstance(exc, ConnectionResetError):
            winerr = getattr(exc, "winerror", None)
            if winerr in (10053, 10054):
                return  # benign — client TCP closed abruptly
        if default_handler is not None:
            default_handler(loop, context)
        else:
            loop.default_exception_handler(context)

    loop = asyncio.get_event_loop()
    # Preserve whatever handler was already there so we layer cleanly.
    default_handler = loop.get_exception_handler()
    loop.set_exception_handler(_filter)


async def _run_agent() -> None:
    """Claim a compatible profile before constructing any mutable services."""
    from core import animation_recovery
    from core.profile_paths import async_profile_writer, get_profile_paths

    paths = get_profile_paths()
    factory = get_runtime().assets_root / "animations"
    async with async_profile_writer(
        "core", paths=paths,
        prepare=lambda: animation_recovery.prepare(factory, paths.animations),
    ):
        # A damaged personal animation library that was repaired: told once in the Bandeja.
        await asyncio.to_thread(animation_recovery.tell, paths.home)
        await _run_agent_services()


async def _run_agent_services() -> None:
    """Run the agent and the WebSocket server concurrently."""
    # Filter out the harmless Windows ProactorEventLoop noise BEFORE
    # we open any sockets — once a client connects and disconnects,
    # the asyncio internals fire the unhandled-callback path.
    _install_proactor_noise_filter()

    agent = IRISAgent()
    await agent.initialize()

    # Expose the live agent on the FastAPI app's state so the
    # `user_text` WebSocket handler in core.websocket_server can call
    # `agent._think(text)` directly. Without this wiring, typed chat
    # messages fell into a `getattr(app.state, "agent", None) is None`
    # branch and the user got the "El cerebro todavía no está listo"
    # error even when IRIS was running.
    app.state.agent = agent

    # Hermes owns wake detection + microphone capture through its native
    # gateway. The runtime stays dormant unless a prior explicit toggle left
    # wake_word.enabled on, or the user clicks IRIS' ear icon this session.
    hermes_wake = HermesWakeRuntime(handle_hermes_wake_event)
    app.state.hermes_wake = hermes_wake

    async def _restore_native_wake() -> None:
        try:
            enabled = read_hermes_wake_settings()["enabled"]
        except ValueError as exc:
            logger.warning("Hermes wake config is invalid: %s", exc)
            return
        if not enabled:
            return
        try:
            restored = await hermes_wake.start_listener(persist=False)
            # The browser can connect while Hermes is still loading.  Push
            # the completed auto-arm state instead of relying only on the
            # earlier WebSocket hello snapshot.
            await broadcast_to_face("hermes_wake_state", restored)
        except Exception as exc:
            from core.hermes_wake import HermesGatewayError
            from core.safe_errors import told

            await handle_hermes_wake_event("wake.error", {"error": told(
                logger, exc, "No pude activar la escucha por voz. Vuelve a activarla con el botón del oído.",
                own=(HermesGatewayError,))})

    wake_restore_task = asyncio.create_task(
        _restore_native_wake(), name="Hermes-wake-auto-arm",
    )

    # F04–F06: automations observe Iris activity and run only rules the user
    # enabled, with "Permitir" in Capability Center. No rule exists by default.
    from core.websocket_server import run_automations

    automations_task = asyncio.create_task(run_automations(), name="Iris-automations")

    # Background tasks: long work Iris leaves running while the conversation goes on.
    from core.websocket_server import run_background_tasks

    background_task = asyncio.create_task(run_background_tasks(), name="Iris-background-tasks")

    # Notices installed apps schedule: shown when due, also with the app's window closed.
    from core.websocket_server import run_app_notices

    app_notices_task = asyncio.create_task(run_app_notices(), name="Iris-app-notices")

    # Reminders and scheduled tasks the engine ran: told once by Iris, or kept in the Bandeja.
    from core.websocket_server import run_cron_deliveries

    cron_task = asyncio.create_task(run_cron_deliveries(), name="Iris-cron-deliveries")

    # Iris' generated app references (skill «iris-apps»): written now, then on every Store change.
    from core.websocket_server import refresh_app_references

    app_references_task = asyncio.create_task(refresh_app_references(), name="Iris-app-references")

    # The games that come with IRIS: installed or updated once Iris is on screen, never before.
    from core.websocket_server import run_included_games

    included_games_task = asyncio.create_task(run_included_games(), name="Iris-included-games")

    # Installed apps the person switched on to start with IRIS: woken once Iris is on screen.
    from core.websocket_server import run_starting_apps

    starting_apps_task = asyncio.create_task(run_starting_apps(), name="Iris-starting-apps")

    # F10: Google connections. Dormant: no login and no read until the person asks in Conexiones.
    from core.websocket_server import run_google_connections

    google_task = asyncio.create_task(run_google_connections(), name="Iris-google-connections")

    # Calendario/Correo from Nous' hosted connectors: off until Permisos allows «Conectores en la nube».
    from core.websocket_server import run_nous_connectors

    nous_task = asyncio.create_task(run_nous_connectors(), name="Iris-nous-connectors")

    # Settings or a chat history that were damaged and kept aside: told once in the Bandeja.
    from core import config_recovery, memory_recovery
    from core.config import get_iris_home

    await asyncio.to_thread(config_recovery.tell, get_iris_home())
    await asyncio.to_thread(memory_recovery.tell, get_iris_home())

    # Voice keys an earlier version saved as plain text: protected by Windows once this one is confirmed.
    from core import voice_keys

    voice_keys_task = asyncio.create_task(voice_keys.protect_saved(), name="Iris-voice-keys")

    # Skills installed from a site IRIS no longer uses, or revoked ones: told once in the Bandeja.
    from core import installed_skills

    installed_skills_task = asyncio.create_task(asyncio.to_thread(installed_skills.tell, get_iris_home()),
                                                name="Iris-installed-skills")

    # The AI engine IRIS started: started again if it dies by itself, never after a stop on purpose.
    from core.engine_supervisor import run_engine_supervisor

    async def _engine_changed(state: dict[str, Any]) -> None:
        if state["state"] == "starting":
            agent.prepare_tools()
        elif state["state"] == "ready":  # just started, or started again: its first turn is the slow one
            agent.prepare_engine()
        await broadcast_to_face("engine_state", state)

    engine_task = asyncio.create_task(run_engine_supervisor(_engine_changed), name="Iris-engine-supervisor")
    if agent.bridge.is_available:  # also an engine IRIS did not start, which nobody supervises
        agent.prepare_engine()

    # ── HTTPS for LAN + authenticated loopback for the native shell ─
    # Browsers gate `navigator.mediaDevices` (camera, mic, WebRTC) behind
    # a "secure context", which means HTTPS or localhost. A phone hitting
    # http://<LAN-IP>:PORT therefore can't use the mic/cam — Silero VAD
    # and WebRTC-based remote features can fail with a cryptic
    # "cannot read properties of undefined (reading 'getUserMedia')".
    # Localhost itself is a secure context, so a loopback-only install does
    # not need TLS (or a certificate warning). When LAN access is enabled we
    # generate HTTPS for remote devices and also expose the same FastAPI app
    # on a second HTTP listener bound *only* to 127.0.0.1. The Tauri shell
    # uses that private listener with its pairing token, avoiding any
    # dangerous "accept invalid certificates" WebView setting.
    from core.tls import ensure_tls_cert, detect_lan_ip
    lan_ip = detect_lan_ip()
    cert_path = key_path = None
    if agent.config.lan_access:
        extra_hosts = [lan_ip] if lan_ip else []
        cert_path, key_path = ensure_tls_cert(extra_hosts)
    tls_enabled = bool(cert_path and key_path)
    app.state.tls_enabled = tls_enabled

    # Build the uvicorn config — pass the cert paths only if we got
    # them. If TLS setup failed we still boot, just over plain HTTP, so
    # the user at least gets the UI on localhost.
    config_kwargs: dict[str, object] = {
        "host":      agent.config.websocket_host,
        "port":      agent.config.websocket_port,
        "log_level": "warning",
    }
    if tls_enabled:
        config_kwargs["ssl_certfile"] = str(cert_path)
        config_kwargs["ssl_keyfile"]  = str(key_path)

    scheme = "https" if tls_enabled else "http"
    port   = agent.config.websocket_port
    console.print(
        f"[bold green]Avatar UI:[/] {scheme}://localhost:{port}/face/"
        + (f"   ·   LAN: {scheme}://{lan_ip}:{port}/face/" if lan_ip else "")
    )
    if agent.config.lan_access and not tls_enabled:
        console.print(
            "[yellow]⚠ HTTPS no se pudo activar — la cámara y el micrófono "
            "del celular no van a funcionar por LAN. Revisa los registros.[/]"
        )

    config = uvicorn.Config(app, **config_kwargs)
    server = uvicorn.Server(config)

    companion_server: uvicorn.Server | None = None
    if tls_enabled:
        loopback_port = agent.config.companion_loopback_port
        if loopback_port == agent.config.websocket_port:
            loopback_port = 8766 if agent.config.websocket_port != 8766 else 8767
            logger.warning(
                "companion_loopback_port matched websocket_port; using %s",
                loopback_port,
            )
        companion_config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=loopback_port,
            log_level="warning",
        )
        companion_server = uvicorn.Server(companion_config)
        console.print(
            f"[dim]Desktop Companion:[/] http://127.0.0.1:"
            f"{loopback_port} (loopback autenticado)"
        )

    from core.companion_auth import (
        clear_companion_runtime,
        get_or_create_companion_token,
        publish_companion_runtime,
    )
    companion_api_port = (
        loopback_port if companion_server is not None else port
    )
    get_or_create_companion_token()
    publish_companion_runtime(
        api_port=companion_api_port,
        iris_os_url=f"{scheme}://127.0.0.1:{port}/face/",
    )

    # Handle shutdown signals
    loop = asyncio.get_event_loop()

    def _signal_handler() -> None:
        asyncio.ensure_future(agent.shutdown())
        server.should_exit = True
        if companion_server is not None:
            companion_server.should_exit = True

    if sys.platform != "win32":
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _signal_handler)

    # Run server and agent loop concurrently
    try:
        services = [server.serve(), agent.run()]
        if companion_server is not None:
            services.append(companion_server.serve())
        await asyncio.gather(*services)
    except KeyboardInterrupt:
        pass
    finally:
        clear_companion_runtime()
        if not wake_restore_task.done():
            wake_restore_task.cancel()
        automations_task.cancel()
        background_task.cancel()  # its runs keep their records; the next start recovers them
        app_notices_task.cancel()  # notices are stored; the next start shows what fell due
        cron_task.cancel()  # every result seen is recorded; the next start delivers the rest
        app_references_task.cancel()  # rewritten from the installed apps at the next start
        starting_apps_task.cancel()
        included_games_task.cancel()  # a game being installed ends first; the rest, at the next start
        google_task.cancel()
        nous_task.cancel()  # what it read was only in memory
        engine_task.cancel()  # the engine outlives Core; only its supervision ends
        voice_keys_task.cancel()  # plain keys keep working; the next start protects them
        installed_skills_task.cancel()  # what was not told yet, the next start tells
        conversation = hermes_wake.voice_conversation
        if conversation is not None:
            cleanup = conversation.stop(restore_wake=False)
            if cleanup is not None:
                await cleanup
        await hermes_wake.close()
        await agent.shutdown()


def main() -> None:
    """Entry point for IRIS."""
    get_runtime()
    # Configure logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        run_event_loop(_run_agent())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

