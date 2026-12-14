"""A local turn's one-time codes reach the model in that turn's message (QA31, 2026-11-28).

In QA31 the codes travelled only at the end of the system message. Hermes 0.23.3 sent that
message with every request, but the model kept reusing the first code it had run, which the
history still showed, and gave up when it was refused. The codes now ride in a short note
after the user's words in the message Hermes receives; the chat and IRIS' memory never see it.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from core import turn_codes, vision_model
from core.hermes_continuity import normalize_messages, normalize_sessions

ROOT = Path(__file__).resolve().parents[1]
TURN = "a" * 32
TASK = "b" * 32
IMAGE = "data:image/png;base64,iVBORw0KGgo="


# ── The note ──────────────────────────────────────────────────────────────


def test_the_note_names_each_code_and_says_older_ones_no_longer_serve():
    both = turn_codes.note(turn=TURN, task=TASK)
    assert both.startswith(turn_codes.NOTE_HEAD) and both.endswith("]") and "\n" not in both
    assert f"código de turno «{TURN}»" in both and f"código de tarea «{TASK}»" in both
    assert "Los de mensajes anteriores ya no sirven." in both and "no se los repitas" in both
    assert turn_codes.note(turn=TURN).count("«") == 1 and "código de tarea" not in turn_codes.note(turn=TURN)
    assert "código de turno" not in turn_codes.note(task=TASK)
    assert turn_codes.note() == ""  # no offer, no note


def test_the_note_goes_after_the_users_words_and_nothing_changes_without_one():
    note = turn_codes.note(turn=TURN)
    assert turn_codes.with_note("¿Qué opinas?", note) == f"¿Qué opinas?\n\n{note}"
    assert turn_codes.with_note("", note) == note
    assert turn_codes.with_note("¿Qué opinas?", "") == "¿Qué opinas?"


def test_strip_removes_only_the_note_also_when_a_preview_cut_it_short():
    note = turn_codes.note(turn=TURN, task=TASK)
    assert turn_codes.strip(f"Mira esto, por favor\n\n{note}") == "Mira esto, por favor"
    assert turn_codes.strip(f"hola {note[:40]}") == "hola"  # Hermes' preview ended inside it
    other = "[IRIS OS · aviso, no es un mensaje del usuario: la tarea «x» terminó.]\nGracias"
    assert turn_codes.strip(other) == other  # other IRIS OS notes are not this one
    assert turn_codes.strip("Uso [corchetes] y «comillas»") == "Uso [corchetes] y «comillas»"


def test_a_transcript_read_back_from_hermes_never_shows_the_note():
    note = turn_codes.note(turn=TURN, task=TASK)
    payload = {"messages": [
        {"role": "user", "content": f"Toma una captura\n\n{note}"},
        {"role": "user", "content": [{"type": "text", "text": f"¿Y esto?\n\n{note}"},
                                     {"type": "image_url", "image_url": {"url": IMAGE}}]},
        {"role": "assistant", "content": "Listo."},
    ]}
    messages = normalize_messages(payload)
    assert [m["content"] for m in messages] == ["Toma una captura", "¿Y esto?\n[Imagen adjunta]", "Listo."]
    assert all(TURN not in m["content"] and TASK not in m["content"] for m in messages)
    [session] = normalize_sessions([{"id": "IRIS-iris", "title": "Charla", "preview": f"Toma una captura {note}"}])
    assert session["preview"] == "Toma una captura"


# ── The turn's message ───────────────────────────────────────────────────


class Bridge:
    is_available = True

    def __init__(self):
        self.sent = []

    def route_context(self):
        return {"profile": None, "session_id": "s", "generation": 1, "token": "default:1", "api_key": ""}

    def start_day_session(self):
        return ""  # the same day: the conversation continues

    async def send_message(self, text, **kwargs):
        self.sent.append({"text": text, **kwargs})
        return {"texto_hablado": "Listo.", "emocion": "neutral", "animacion_virtual": "idle"}


def agent_for(bridge):
    from core.agent import IRISAgent

    agent = IRISAgent.__new__(IRISAgent)
    agent.bridge = bridge
    agent._continuity_active = False
    agent._build_emotion_context = lambda: ""
    agent._on_tool_progress = lambda event: None
    return agent


def test_hermes_gets_the_note_after_the_words_and_the_rules_in_the_system_context():
    bridge = Bridge()
    note = turn_codes.note(turn=TURN, task=TASK)
    asyncio.run(agent_for(bridge)._think("¿Qué opinas de lo que tengo abierto?", turn_context="Reglas del turno.",
                                         turn_note=note))
    [sent] = bridge.sent
    assert sent["text"] == f"¿Qué opinas de lo que tengo abierto?\n\n{note}"
    assert sent["memory_summary"] == "Reglas del turno."  # the system context carries no code
    asyncio.run(agent_for(bridge)._think("Hola"))
    assert bridge.sent[-1]["text"] == "Hola"


def test_a_vision_model_never_reads_the_note(monkeypatch, tmp_path):
    bridge = Bridge()
    prompts = []
    # The analysis is recorded as the profile's last one (a module-level dict): keep it in
    # this test, or a later test that expects no analysis yet finds this one.
    monkeypatch.setattr(vision_model, "_last", {})
    monkeypatch.setattr(vision_model, "profile_home", lambda profile: tmp_path / "hermes")
    monkeypatch.setattr(vision_model, "read_configured", lambda home: vision_model.configured(
        {"auxiliary": {"vision": {"provider": "fake-v", "model": "ojo"}}}))

    async def analyze(home, images, prompt, **kwargs):
        prompts.append(prompt)
        return {"analyses": ["Una manzana roja."], "planned": {}, "route": {"provider": "fake-v", "model": "ojo"}}

    monkeypatch.setattr(vision_model, "analyze", analyze)
    note = turn_codes.note(task=TASK)  # an image turn is offered the task code only
    asyncio.run(agent_for(bridge)._think("¿qué es?", images=[IMAGE], turn_note=note))
    assert prompts and all(TASK not in prompt for prompt in prompts)
    [sent] = bridge.sent
    assert "Una manzana roja." in sent["text"] and sent["text"].endswith(f"¿qué es?\n\n{note}")


# ── The skill says where the code is ─────────────────────────────────────


def test_the_skill_and_its_scripts_point_at_the_note():
    skill = ROOT / ".hermes" / "skills" / "iris-os"
    head = "[IRIS OS · códigos de este mensaje"
    assert head == turn_codes.NOTE_HEAD
    for relative in ("SKILL.md", "references/vision.md", "references/background.md",
                     "scripts/visual_request.py", "scripts/background_task.py"):
        assert head in (skill / relative).read_text(encoding="utf-8"), relative
