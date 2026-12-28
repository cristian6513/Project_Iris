"""A long reply starts to show and sound with its first part (audit 2026-12-23, N04)."""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import core.agent as agent_module
import core.tts as tts_module
import core.websocket_server as server
from core.speech_text import text_for_speech
from core.spoken_reply import CLOUD, LOCAL, ISOLATED, code_in, covers_the_rest, split_for_voice
from core.tts import EdgeTTSProvider, ElevenLabsTTSProvider, IsolatedExtraTTSProvider, TextToSpeech, audio_seconds

SENTENCES = [f"Esta es la frase número {name} de una respuesta bastante larga para Iris." for name in (
    "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez")]
LONG = " ".join(SENTENCES)
FRAME = b"\xff\xf3\x64" + b"x" * 141  # 24 ms


# ── Where a text may be cut ─────────────────────────────────────

@pytest.mark.parametrize("text, groups", [
    ("Hola. ¿Qué tal? ¡Bien!", ["Hola.", "¿Qué tal?", "¡Bien!"]),
    ("El Dr. Pérez llegó. Luego se fue.", ["El Dr. Pérez llegó.", "Luego se fue."]),
    ("A las 3.30 p. m. Llega la Sra. Gómez con J. R. R. Tolkien.", None),
    ("Cuesta 3.5 dólares. Mide 1.250,75 metros.", ["Cuesta 3.5 dólares.", "Mide 1.250,75 metros."]),
    ("Mira https://iris-os.cloud/demo/?a=1. Luego me cuentas.",
     ["Mira https://iris-os.cloud/demo/?a=1.", "Luego me cuentas."]),
    ("No sé... Tal vez mañana. Ya veremos.", ["No sé... Tal vez mañana.", "Ya veremos."]),
    ("No sé… Tal vez mañana", None),
    ("1. Abre el panel. 2. Pulsa Guardar.", ["1. Abre el panel.", "2. Pulsa Guardar."]),
    ("1. Abre el panel.\n2. Pulsa Guardar\nLeche", ["1. Abre el panel.", "2. Pulsa Guardar", "Leche"]),
    ("¿Y si llueve. Qué hacemos? Nada.", ["¿Y si llueve. Qué hacemos?", "Nada."]),
    ("(Un apunte. Con dos frases.) Sigo.", ["(Un apunte. Con dos frases.)", "Sigo."]),
    ("Dijo «Ven. Ahora.» y se fue. Fin.", ["Dijo «Ven. Ahora.» y se fue.", "Fin."]),
    ("EE. UU. Ganó. Fig. 3. Muestra algo", ["EE. UU. Ganó.", "Fig. 3. Muestra algo"]),
    ("Fin; o casi: depende, etc. Nada más", None),
    ("こんにちは。元気ですか？はい。", ["こんにちは。", "元気ですか？", "はい。"]),
    ("sin ningún punto donde cortar", None),
])
def test_a_text_is_only_cut_between_sentences(text, groups):
    assert split_for_voice(text, (1, 1)) == (groups or [text])


def test_code_is_never_cut_and_no_word_is_lost():
    reply = "Prueba esto:\n```python\nx = 1\nprint(\"Hola. Adiós.\")\n\ny = 2\n```\nY ya está. Me cuentas."
    spoken = text_for_speech(reply)
    groups = split_for_voice(spoken, (1, 1), code_in(reply))
    assert [group for group in groups if "x = 1" in group and "y = 2" in group]
    assert " ".join(groups).split() == spoken.split()


@pytest.mark.parametrize("pieces", [CLOUD, LOCAL], ids=["cloud", "local"])
def test_the_groups_never_say_more_than_the_reply(pieces):
    groups = split_for_voice(LONG, pieces.sizes)
    assert len(groups) > 1 and " ".join(groups) == LONG
    assert sum(map(len, groups)) <= len(LONG)  # what a paid voice charges for


def test_a_slow_voice_starts_only_when_it_can_go_on_without_gaps():
    assert covers_the_rest(ready=1, missing=0, next_piece=0, pace=9)           # nothing else to make
    assert covers_the_rest(ready=8, missing=60, next_piece=20, pace=0.3)       # faster than speech
    assert not covers_the_rest(ready=8, missing=60, next_piece=20, pace=0.5)   # the next one would be late
    assert not covers_the_rest(ready=60, missing=40, next_piece=20, pace=3)    # three times slower than speech
    assert covers_the_rest(ready=200, missing=40, next_piece=20, pace=3)


# ── Fakes ───────────────────────────────────────────────────────

class Microsoft:
    """The service: two seconds of audio per sentence, each one sent when the test lets it."""

    def __init__(self, sentences, *, fails_at=None, boundaries=True):
        self.sentences, self.fails_at, self.boundaries = sentences, fails_at, boundaries
        self.requests, self.closed = [], 0
        self.gates = [asyncio.Event() for _ in sentences]

    def Communicate(self, text, _voice):  # noqa: N802 - the library's own name
        self.requests.append(text)
        return SimpleNamespace(stream=self.stream)

    async def stream(self):
        try:
            for index, sentence in enumerate(self.sentences):
                await self.gates[index].wait()
                if index == self.fails_at:
                    raise ConnectionResetError
                yield {"type": "audio", "data": FRAME * 83 + bytes([0xff, 0xf3, 0x64, index]) + FRAME[4:]}
                if self.boundaries:
                    yield {"type": "SentenceBoundary", "offset": index * 20_160_000, "duration": 20_160_000,
                           "text": sentence}
        finally:
            self.closed += 1

    def let(self, *indexes):
        for index in indexes or range(len(self.gates)):
            self.gates[index].set()


def edge(monkeypatch, service, patience=0.02):
    monkeypatch.setitem(sys.modules, "edge_tts", service)
    monkeypatch.setattr(tts_module, "PATIENCE", patience)
    provider = EdgeTTSProvider()
    provider._available = True
    return voice_of(provider)


def voice_of(provider):
    tts = TextToSpeech(SimpleNamespace(tts_allow_remote_fallback=False))
    tts._provider = provider
    tts._follow_saved_voice = AsyncMock()
    return tts


async def until(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(0.001)


async def all_of(parts):
    return [part async for part in _each(parts)]


async def _each(parts):
    while (part := await parts.next()) is not None:
        yield part


# ── Microsoft ───────────────────────────────────────────────────

def test_the_first_sentence_of_microsoft_does_not_wait_for_the_rest(monkeypatch):
    async def scenario():
        service = Microsoft(SENTENCES)
        parts = await edge(monkeypatch, service).speak_in_parts(LONG)
        service.let(0, 1)
        async with asyncio.timeout(1):
            first = await parts.next()
        assert first.text == SENTENCES[0] and first.seconds == pytest.approx(2.0, abs=0.05)
        waiting = asyncio.create_task(parts.next())
        await asyncio.sleep(0.02)
        assert not waiting.done()
        service.let()
        second = await waiting
        others = await all_of(parts)
        # One request: the same intonation as the whole reply, and the same bytes.
        assert service.requests == [LONG]
        lead = 2 * len(FRAME)
        whole = first.audio + b"".join(part.audio[lead:] for part in (second, *others))
        assert whole == b"".join(FRAME * 83 + bytes([0xff, 0xf3, 0x64, index]) + FRAME[4:] for index in range(10))
        assert second.audio[:lead] == first.audio[-lead:]  # what an MP3 decoder needs from before
        assert " ".join(part.text for part in (first, second, *others)) == LONG
        assert not parts.failed and service.closed == 1

    asyncio.run(scenario())


def test_a_reply_microsoft_finishes_soon_is_not_cut(monkeypatch):
    async def scenario():
        service = Microsoft(SENTENCES[:3])
        service.let()
        parts = await edge(monkeypatch, service, patience=1).speak_in_parts(" ".join(SENTENCES[:3]))
        whole = await all_of(parts)
        assert len(whole) == 1 and len(whole[0].audio) == 3 * 84 * len(FRAME)

    asyncio.run(scenario())


def test_without_sentence_marks_the_audio_goes_whole(monkeypatch):
    async def scenario():
        service = Microsoft(SENTENCES, boundaries=False)
        service.let()
        parts = await edge(monkeypatch, service).speak_in_parts(LONG)
        whole = await all_of(parts)
        assert len(whole) == 1 and len(whole[0].audio) == 10 * 84 * len(FRAME)

    asyncio.run(scenario())


def test_short_replies_and_the_windows_voice_go_as_always(monkeypatch):
    async def scenario():
        assert await edge(monkeypatch, Microsoft([])).speak_in_parts("Claro, ahora mismo lo miro.") is None
        assert await voice_of(tts_module.WindowsVoiceProvider()).speak_in_parts(LONG) is None
        assert await voice_of(ElevenLabsTTSProvider("k", "v")).speak_in_parts(" ".join(SENTENCES[:3])) is None

    asyncio.run(scenario())


def test_a_voice_cut_halfway_gives_the_sentences_it_has_and_says_why(monkeypatch):
    async def scenario():
        service = Microsoft(SENTENCES, fails_at=3)
        service.let()
        parts = await edge(monkeypatch, service).speak_in_parts(LONG)
        said = await all_of(parts)
        assert " ".join(part.text for part in said) == " ".join(SENTENCES[:2])
        assert parts.failed and "conexión a internet" in parts.failure
        assert service.requests == [LONG]

    asyncio.run(scenario())


def test_a_service_that_goes_quiet_does_not_leave_iris_hanging(monkeypatch):
    async def scenario():
        monkeypatch.setattr(EdgeTTSProvider, "STALL_SECONDS", 0.05)
        service = Microsoft(SENTENCES)
        service.let(0, 1)
        parts = await edge(monkeypatch, service).speak_in_parts(LONG)
        async with asyncio.timeout(1):
            assert len(await all_of(parts)) == 1
        assert parts.failed and service.closed == 1

    asyncio.run(scenario())


def test_the_length_of_microsoft_audio_needs_no_decoder(monkeypatch):
    monkeypatch.setattr(tts_module, "decode_audio", lambda _audio: pytest.fail("decoded"))
    assert audio_seconds(FRAME * 100) == pytest.approx(2.4)


# ── One request per group ───────────────────────────────────────

class Paid(ElevenLabsTTSProvider):
    def __init__(self, fails_at=None):
        super().__init__("k", "v")
        self.asked, self.fails_at, self.last_error = [], fails_at, ""

    async def synthesize(self, text):
        self.asked.append(text)
        if len(self.asked) - 1 == self.fails_at:
            self.last_error = "Sin saldo."
            return b"", []
        return b"ID3 " + text.encode(), []


def test_a_paid_voice_is_asked_once_per_group_and_only_one_ahead():
    async def scenario():
        voice = Paid()
        parts = await voice_of(voice).speak_in_parts(LONG)
        first = await parts.next()
        await asyncio.sleep(0.01)
        assert len(voice.asked) == 2  # the one that sounds and the next
        others = await all_of(parts)
        assert " ".join(voice.asked) == LONG
        assert b" ".join(part.audio[4:] for part in (first, *others)).decode() == LONG

        stopped = Paid()
        parts = await voice_of(stopped).speak_in_parts(LONG)
        await parts.next()
        parts.close()
        await asyncio.sleep(0.01)
        assert len(stopped.asked) <= 2 and await parts.next() is None

    asyncio.run(scenario())


def test_a_paid_voice_that_fails_halfway_is_not_paid_again():
    async def scenario():
        voice = Paid(fails_at=1)
        parts = await voice_of(voice).speak_in_parts(LONG)
        assert len(await all_of(parts)) == 1
        assert parts.failed and parts.failure == "Sin saldo." and len(voice.asked) == 2

    asyncio.run(scenario())


def test_stopping_lets_a_short_request_of_a_local_engine_finish(monkeypatch):
    # Cancelling it would close the engine, and the next reply would load the model again.
    async def scenario(finish_within):
        monkeypatch.setattr(tts_module, "ISOLATED", type(ISOLATED)(
            whole_up_to=ISOLATED.whole_up_to, sizes=ISOLATED.sizes, ahead=None, waits_for_cover=True,
            finish_within=finish_within))
        asked, ended, go = [], [], asyncio.Event()

        class Engine(IsolatedExtraTTSProvider):
            def __init__(self):
                self.last_error = ""

            async def synthesize(self, text):
                asked.append(text)
                try:
                    await go.wait()
                    ended.append("done")
                except asyncio.CancelledError:
                    ended.append("killed")
                    raise
                return b"RIFF", []

        parts = await voice_of(Engine()).speak_in_parts(LONG)
        await until(lambda: asked)
        parts.close()
        await asyncio.sleep(0.05)
        go.set()
        await until(lambda: ended)
        await asyncio.sleep(0.01)
        return asked, ended

    asked, ended = asyncio.run(scenario(5))
    assert ended == ["done"] and len(asked) == 1  # nothing else is made
    assert asyncio.run(scenario(0.01))[1] == ["killed"]


# ── The reply, with its window ──────────────────────────────────

class Window:
    def __init__(self, name="room", **capabilities):
        self.sent, self.name = [], name
        server._surface_registry.connect(self)
        server._surface_registry.register_ready(self, {
            "role": "face", "surface_id": name, "visible": True, "focused": True,
            "capabilities": {"plays_tts": True, "reports_tts_playback": True, **capabilities}})

    async def send_text(self, raw):
        import json
        event = json.loads(raw)
        self.sent.append((event["type"], event.get("payload")))

    async def send_json(self, event):
        self.sent.append((event["type"], event.get("payload")))

    def kinds(self):
        return [kind for kind, _payload in self.sent if kind in {"speech_start", "subtitle", "tts_audio", "speech_end",
                                                                 "voice_unavailable"}]

    def audios(self):
        return [payload for kind, payload in self.sent if kind == "tts_audio"]

    def ended(self, status="ended"):
        return server._tts_playback.answer(self, {"playback_id": self.audios()[-1]["playback_id"], "status": status})


@pytest.fixture
def windows(monkeypatch):
    registry = type(server._surface_registry)()
    monkeypatch.setattr(server, "_surface_registry", registry)
    monkeypatch.setattr(server.app.state, "hermes_wake", None, raising=False)
    monkeypatch.setattr("core.windows_voice.supported", lambda: True)

    async def send(event, payload):
        for window in registry.clients():
            await window.send_json({"type": event, "payload": payload})

    for module in (server, agent_module):
        monkeypatch.setattr(module, "broadcast_to_face", send)
    return registry


def respond(tts, text=LONG, **options):
    agent = SimpleNamespace(tts=tts, _speak_lock=asyncio.Lock())
    return asyncio.create_task(agent_module.IRISAgent._respond(
        agent, {"texto_hablado": text, "emocion": "feliz", "animacion_virtual": "idle"}, **options))


def test_text_and_voice_start_together_with_the_first_part_and_only_once(monkeypatch, windows):
    async def scenario():
        room, service = Window(), Microsoft(SENTENCES)
        reply = respond(edge(monkeypatch, service))
        await asyncio.sleep(0.05)
        assert room.kinds() == []  # no text before the voice: the owner's choice
        service.let(0, 1)
        await until(room.audios)
        assert room.kinds() == ["speech_start", "subtitle", "tts_audio"]
        assert next(payload for kind, payload in room.sent if kind == "speech_start")["text"] == LONG
        assert room.audios()[0]["text"] == SENTENCES[0]
        service.let()
        while not reply.done():
            count = len(room.audios())
            assert room.ended()
            await until(lambda: reply.done() or len(room.audios()) > count)
        assert await reply is True
        kinds = room.kinds()
        assert kinds.count("tts_audio") > 1 and kinds.count("speech_start") == kinds.count("subtitle") == 1
        assert kinds[-1] == "speech_end" and kinds.count("speech_end") == 1

    asyncio.run(scenario())


def test_stop_drops_a_part_that_was_ready(monkeypatch, windows):
    async def scenario():
        room, service = Window(), Microsoft(SENTENCES)
        tts = edge(monkeypatch, service)
        reply = respond(tts)
        service.let(0, 1)
        await until(room.audios)
        service.let()                 # the others are ready while the first one sounds
        await asyncio.sleep(0.02)
        await tts.stop()              # what «Detener» does first
        room.ended("ended")           # the first part ended at that very moment
        await reply
        assert len(room.audios()) == 1
        assert "voice_unavailable" not in room.kinds()  # stopped, not broken

        # The whole turn cancelled, as in the chat.
        service = Microsoft(SENTENCES)
        reply = respond(edge(monkeypatch, service))
        service.let(0, 1)
        await until(lambda: len(room.audios()) == 2)
        reply.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reply
        service.let()
        await asyncio.sleep(0.02)
        assert len(room.audios()) == 2 and service.closed == 1

        # «Detener» in the same instant as a part ends still counts as stopped.
        service = Microsoft(SENTENCES)
        service.let()
        reply = respond(edge(monkeypatch, service))
        await until(lambda: len(room.audios()) == 3)
        room.ended()
        reply.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reply
        assert len(room.audios()) == 3

    asyncio.run(scenario())


@pytest.mark.parametrize("how", ["closed", "failed"])
def test_the_rest_never_jumps_to_another_window_or_to_the_speakers(monkeypatch, windows, how):
    async def scenario():
        room, service = Window(), Microsoft(SENTENCES)
        tts = edge(monkeypatch, service)
        tts.play_audio = AsyncMock(return_value=True)
        reply = respond(tts)
        service.let()
        await until(room.audios)
        other = Window("companion")
        if how == "closed":
            server._tts_playback.disconnect(room)
            windows.disconnect(room)
        else:
            room.ended("failed")
        await reply
        assert not other.audios() and len(room.audios()) == 1
        tts.play_audio.assert_not_awaited()

    asyncio.run(scenario())


def test_the_window_that_began_goes_on_although_another_one_opens(monkeypatch, windows):
    async def scenario():
        room, service = Window(), Microsoft(SENTENCES)
        reply = respond(edge(monkeypatch, service))
        service.let(0, 1)
        await until(room.audios)
        other = Window("companion")
        windows.mark_interaction(other)
        assert windows.audio_owner() is other
        service.let()
        while not reply.done():
            count = len(room.audios())
            room.ended()
            await until(lambda: reply.done() or len(room.audios()) > count)
        assert len(room.audios()) > 1 and not other.audios()

    asyncio.run(scenario())


def test_a_voice_that_fails_halfway_keeps_the_text_and_offers_the_windows_voice(monkeypatch, windows):
    async def scenario():
        room, service = Window(), Microsoft(SENTENCES, fails_at=3)
        reply = respond(edge(monkeypatch, service))
        service.let()
        while not reply.done():
            count = len(room.audios())
            await until(lambda: reply.done() or len(room.audios()) >= max(1, count))
            if room.audios():
                room.ended()
            await asyncio.sleep(0.005)
        assert next(payload for kind, payload in room.sent if kind == "speech_start")["text"] == LONG
        assert room.kinds()[-2:] == ["speech_end", "voice_unavailable"]
        notice = room.sent[-1][1]
        assert notice["message"].startswith("Iris no pudo terminar de hablar.") and notice["offer"] == "windows_voice"
        assert "conexión a internet" in notice["message"]

    asyncio.run(scenario())


def test_a_long_reply_without_any_voice_is_told_as_always(monkeypatch, windows):
    async def scenario():
        room, service = Window(), Microsoft(SENTENCES, fails_at=0)
        service.let()
        assert await respond(edge(monkeypatch, service)) is True
        assert room.kinds() == ["speech_start", "subtitle", "speech_end", "voice_unavailable"]
        assert room.sent[-1][1]["message"].startswith("Iris no pudo hablar.")
        assert room.sent[-1][1]["offer"] == "windows_voice"

    asyncio.run(scenario())


def test_an_old_page_that_cannot_confirm_the_end_gets_the_reply_whole(monkeypatch, windows):
    async def scenario():
        Window(reports_tts_playback=False)
        tts = SimpleNamespace(speak=AsyncMock(return_value=(b"FALLBACK_FAILED", [])), speak_in_parts=AsyncMock(),
                              last_failure="")
        await respond(tts)
        tts.speak_in_parts.assert_not_awaited()

    asyncio.run(scenario())


def test_without_a_window_the_parts_sound_in_order_in_the_speakers(monkeypatch, windows):
    async def scenario():
        service, played = Microsoft(SENTENCES), []
        tts = edge(monkeypatch, service)

        async def play_audio(audio, **_options):
            played.append(len(audio))
            service.let()
            await asyncio.sleep(0.01)
            return True

        tts.play_audio = play_audio
        service.let(0, 1)
        assert await respond(tts) is True
        assert len(played) > 1 and played[0] == 84 * len(FRAME)

    asyncio.run(scenario())


def test_a_result_that_no_longer_matters_says_nothing_and_frees_the_voice(monkeypatch, windows):
    async def scenario():
        room, service = Window(), Microsoft(SENTENCES)
        service.let(0, 1)
        assert await respond(edge(monkeypatch, service), still_relevant=lambda: False) is False
        await asyncio.sleep(0.01)
        assert room.kinds() == [] and service.closed == 1

    asyncio.run(scenario())
