"""Reminders and scheduled tasks: Core tells each finished engine run once, or keeps it in the Bandeja.

QA on 0.9.12 (2026-12-11): a reminder the engine ran with ``deliver='local'`` reached nobody,
because only the side panel, while open, announced cron results. Here the documents are written
as Hermes 1.0.0 writes them, in a temporary engine home; Core's real delivery runs with the
camera tests' sockets and agent.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core import cron_deliveries as cd
from core.hermes_cron import list_cron_outputs, parse_run_document
from core.inbox_api import InboxService
from core.inbox_contracts import from_cron
from tests import test_f03b_vision_snapshot as camera

core, turn = camera.core, camera.turn
REMINDER = "¡Hora de revisar el correo!"


def run_document(name: str, prompt: str, response: str, *, failed_error: str = "") -> str:
    """A run document as Hermes 1.0.0's scheduler writes it (cron/scheduler.py ``run_job``)."""
    head = (f"# Cron Job: {name}{' (FAILED)' if failed_error else ''}\n\n**Job ID:** abc123\n"
            "**Run Time:** 2026-12-11 20:01:00\n**Schedule:** once in 2m\n\n")
    if failed_error:
        return (head + f"## Prompt\n\n{prompt}\n\n"
                f"## Error\n\n```\nTraceback (most recent call last):\n  ...\n{failed_error}\n```\n")
    return (head + f"**Prompt Characters:** {len(prompt)}\n## Prompt\n\n{prompt}\n\n"
            f"**Response Characters:** {len(response)}\n## Response\n\n{response}\n")


class EngineHome:
    """A temporary engine profile: its jobs list and its run documents."""

    def __init__(self, root: Path):
        self.root = root
        (root / "cron" / "output").mkdir(parents=True)
        self.jobs: list[dict] = []
        self._write_jobs()

    def _write_jobs(self):
        (self.root / "cron" / "jobs.json").write_text(json.dumps({"jobs": self.jobs}), "utf-8")

    def job(self, job_id: str, name: str, deliver="local", origin=None):
        self.jobs.append({"id": job_id, "name": name, "deliver": deliver, "origin": origin})
        self._write_jobs()

    def run(self, job_id: str, text: str, *, name="Revisar el correo", stamp="2026-12-11_20-01-00",
            age_s: float = 0.0, failed_error: str = "", raw: str | None = None) -> Path:
        folder = self.root / "cron" / "output" / job_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{stamp}.md"
        prompt = "Escribe solo este recordatorio para el usuario, en una frase breve: revisar el correo."
        path.write_text(raw if raw is not None else run_document(name, prompt, text, failed_error=failed_error),
                        "utf-8")
        if age_s:
            moment = time.time() - age_s
            os.utime(path, (moment, moment))
        return path


@pytest.fixture
def engine(tmp_path):
    return EngineHome(tmp_path / "hermes")


@pytest.fixture
def store(tmp_path, engine):
    made = cd.CronDeliveryStore(tmp_path / "iris" / cd.STORE_NAME)
    assert made.sync(engine.root) == []  # the first look only records what was already there
    return made


# ── The run documents ─────────────────────────────────────────────────────


def test_a_hermes_1_0_document_gives_its_answer_even_when_the_prompt_quotes_the_heading():
    prompt = "Responde con este formato:\n## Response\n\ncualquier cosa"
    info = parse_run_document(run_document("Correo", prompt, REMINDER))
    assert info == {"name": "Correo", "run_time": "2026-12-11 20:01:00", "outcome": "completed",
                    "text": REMINDER, "error": ""}


def test_an_iris_reply_contract_is_read_as_what_iris_says():
    contract = json.dumps({"texto_hablado": REMINDER, "emocion": "feliz", "animacion_virtual": "wave"})
    assert parse_run_document(run_document("Correo", "p", contract))["text"] == REMINDER


@pytest.mark.parametrize("response", ["[SILENT]", "NO_REPLY", "Nada nuevo.\n[SILENT]", "(No response generated)"])
def test_a_run_with_nothing_to_say_is_silent(response):
    assert parse_run_document(run_document("Monitor", "p", response))["outcome"] == "silent"


def test_silent_and_script_documents_are_told_apart():
    silent = "# Cron Job: Vigilar\n\n**Job ID:** j\n**Run Time:** t\n**Mode:** no_agent (script)\n**Status:** silent (empty output)\n"
    script = "# Cron Job: Vigilar\n\n**Job ID:** j\n**Run Time:** t\n**Mode:** no_agent (script)\n\n---\n\nEl disco está al 95 %.\n"
    broken = "# Cron Job: Vigilar\n\n**Job ID:** j\n**Mode:** no_agent (script)\n**Status:** script failed\n\nexit 2: sin permiso\n"
    assert parse_run_document(silent)["outcome"] == "silent"
    assert parse_run_document(script) == {"name": "Vigilar", "run_time": "t", "outcome": "completed",
                                          "text": "El disco está al 95 %.", "error": ""}
    assert parse_run_document(broken)["outcome"] == "failed"
    assert parse_run_document(broken)["error"] == "exit 2: sin permiso"


def test_a_failed_run_keeps_its_name_and_the_last_line_of_its_error():
    info = parse_run_document(run_document("Correo", "p", "", failed_error="RuntimeError: modelo no disponible"))
    assert info["name"] == "Correo" and info["outcome"] == "failed"
    assert info["error"] == "... RuntimeError: modelo no disponible"


def test_the_routines_list_reads_framed_documents_too(engine, monkeypatch):
    prompt = "Un prompt que cita\n## Response\n\nmal"
    engine.run("abc123", "", raw=run_document("Correo", prompt, REMINDER))
    monkeypatch.setattr("core.hermes_cron._hermes_home", lambda: engine.root)
    [output] = list_cron_outputs(job_id="abc123")["outputs"]
    assert output["text"] == REMINDER


@pytest.mark.parametrize("job, mine", [
    ({"deliver": "local"}, True),
    ({"deliver": None}, True),
    ({"deliver": "origin", "origin": None}, True),  # created in IRIS OS: the engine has no chat for it
    ({"deliver": "origin", "origin": {"platform": "api_server", "chat_id": "x"}}, True),
    ({"deliver": "origin", "origin": {"platform": "telegram", "chat_id": "1"}}, False),
    ({"deliver": "telegram:-100123"}, False),
    ({"deliver": "inbox"}, False),
    ({"deliver": ["local", "telegram"]}, True),
    (None, True),  # an unknown job: its result is never lost
])
def test_only_results_meant_for_iris_os_are_told_here(job, mine):
    assert cd.addresses_iris(job) is mine


# ── The store ─────────────────────────────────────────────────────────────


def test_documents_from_before_the_store_are_never_announced(tmp_path, engine):
    engine.job("old1", "Viejo")
    engine.run("old1", "Resultado antiguo")
    made = cd.CronDeliveryStore(tmp_path / "iris.db")
    assert made.sync(engine.root) == []
    assert made.sync(engine.root) == [] and made.inbox_rows() == []
    engine.run("old1", "Resultado nuevo", stamp="2026-12-12_09-00-00")
    [pending] = made.sync(engine.root)
    assert made.get(pending)["text"] == "Resultado nuevo"


def test_each_document_is_recorded_once_and_handed_out_once(store, engine):
    engine.job("abc123", "Revisar el correo")
    engine.run("abc123", REMINDER)
    [row_id] = store.sync(engine.root)
    assert store.sync(engine.root) == [row_id]  # still waiting, never a second row
    row = store.claim(row_id)
    assert row["text"] == REMINDER and row["job_name"] == "Revisar el correo"
    assert store.claim(row_id) is None  # a second Core or a repeated call never tells it again
    assert store.sync(engine.root) == []
    assert store.settle(row_id, "delivered") is True and store.settle(row_id, "inbox") is False


def test_silent_runs_and_runs_sent_elsewhere_are_recorded_and_never_shown(store, engine):
    engine.job("mon1", "Vigilar precios")
    engine.job("tg1", "Resumen por Telegram", deliver="telegram:-100123")
    engine.run("mon1", "[SILENT]")
    engine.run("tg1", "Resumen del día")
    assert store.sync(engine.root) == []
    reasons = {row["job_id"]: (row["delivery"], row["reason"]) for row in store._rows("1=1")}
    assert reasons == {"mon1": ("skipped", "silent"), "tg1": ("skipped", "elsewhere")}
    assert store.inbox_rows() == []


def test_named_profiles_are_watched_and_temporary_files_ignored(store, engine):
    named = EngineHome(engine.root / "profiles" / "trabajo")
    named.job("w1", "Reunión")
    named.run("w1", "Tu reunión empieza en 10 minutos.")
    (engine.root / "cron" / "output" / "abc123").mkdir()
    (engine.root / "cron" / "output" / "abc123" / ".output_tmp.md").write_text("a medias", "utf-8")
    [row_id] = store.sync(engine.root)
    assert store.get(row_id)["profile"] == "trabajo"


def test_a_restart_during_a_presentation_keeps_it_in_the_bandeja_untold(tmp_path, store, engine):
    engine.job("abc123", "Revisar el correo")
    engine.run("abc123", REMINDER)
    [row_id] = store.sync(engine.root)
    store.claim(row_id)  # Core stopped while Iris was saying it
    again = cd.CronDeliveryStore(store.path)
    assert again.recover() == 1
    row = again.get(row_id)
    assert (row["delivery"], row["reason"], row["inbox_status"]) == ("inbox", "interrupted", "pending")
    assert again.sync(engine.root) == [] and again.claim(row_id) is None


def test_the_bandeja_shows_told_results_as_read_and_kept_ones_unread(store, engine):
    engine.job("abc123", "Revisar el correo")
    engine.job("fail1", "Informe")
    engine.run("abc123", REMINDER)
    engine.run("fail1", "", failed_error="RuntimeError: modelo no disponible")
    told, kept = store.sync(engine.root)
    store.claim(told), store.claim(kept)
    store.settle(told, "delivered")
    store.settle(kept, "inbox", reason="failed")
    service = InboxService(store=lambda: None, store_problem=lambda: "", cron=lambda: store)
    snapshot = service.snapshot()
    items = {item["source_id"]: item for item in snapshot["items"]}
    assert snapshot["sources"]["cron"] == {"status": "ok", "message": ""} and snapshot["unread"] == 1
    assert items[told]["origin"] == "cron" and items[told]["delivery"]["status"] == "read"
    assert items[told]["title"] == "Revisar el correo" and items[told]["text"] == REMINDER
    assert items[kept]["outcome"] == "failed" and items[kept]["delivery"]["status"] == "pending"
    assert items[kept]["text"].startswith("No pudo terminar.") and "modelo no disponible" in items[kept]["text"]
    read = service.act(items[kept]["key"], "read", expected_revision=items[kept]["delivery"]["revision"])
    assert read["changed"] is True and read["unread"] == 0
    with pytest.raises(HTTPException) as stale:
        service.act(items[kept]["key"], "dismiss", expected_revision=items[kept]["delivery"]["revision"])
    assert stale.value.status_code == 409
    gone = service.act(items[told]["key"], "dismiss", expected_revision=items[told]["delivery"]["revision"])
    assert gone["item"]["delivery"]["status"] == "dismissed" and gone["item"]["actions"] == ["restore"]


def test_an_unreadable_store_is_reported_not_shown_as_empty():
    service = InboxService(store=lambda: None, store_problem=lambda: "", cron=lambda: None)
    assert service.snapshot()["sources"]["cron"]["status"] == "unavailable"


def test_a_cron_item_is_a_result_or_a_failure_never_a_rule():
    row = {"id": "a" * 32, "outcome": "completed", "text": "hola", "error": "", "inbox_status": "pending",
           "job_name": "", "revision": 1, "delivery": "inbox", "delivered_at": 5.0, "read_at": None,
           "dismissed_at": None, "written_at": 4.0, "updated_at": 5.0}
    item = from_cron(profile="default", row=row)
    assert item.title == "Tarea programada" and item.outcome == "completed" and item.rule_id is None


def test_forgotten_documents_are_pruned_only_once_the_engine_removed_them(store, engine):
    engine.job("mon1", "Vigilar")
    old = engine.run("mon1", "[SILENT]", age_s=30 * 86_400)
    kept = engine.run("mon1", "[SILENT]", stamp="2026-12-01_00-00-00", age_s=30 * 86_400)
    store.sync(engine.root)
    old.unlink()
    assert store.prune(engine.root) == 1
    assert {row["output_key"] for row in store._rows("1=1")} == {f"default:mon1/{kept.name}"}
    assert store.sync(engine.root) == []  # the remaining one is not taken for new


def test_the_history_note_says_what_was_told_and_what_waits():
    told = {"delivery": "delivered", "delivered_at": time.mktime((2026, 12, 11, 20, 1, 0, 0, 0, -1)),
            "written_at": 0, "job_name": "Revisar el correo", "text": REMINDER}
    kept = dict(told, delivery="inbox", job_name="Informe")
    note = cd.history_note([told, kept])
    assert note.startswith("[IRIS OS · aviso, no es un mensaje del usuario:")
    assert f"a las 20:01 IRIS OS le dijo al usuario el resultado de la tarea programada «Revisar el correo»: «{REMINDER}»" in note
    assert "«Informe» y su resultado quedó en la Bandeja de IRIS OS" in note
    assert "Hermes" not in note


def test_a_presentation_says_a_reminder_as_written_and_announces_the_rest():
    row = {"job_name": "Correo", "outcome": "completed", "text": REMINDER, "emotion": "feliz"}
    assert cd.presentation(row) == ({"texto_hablado": REMINDER, "emocion": "feliz", "animacion_virtual": "idle"},
                                    False)
    long, keep = cd.presentation(dict(row, text="x" * (cd.SPOKEN_CHARS + 1)))
    assert keep and long["texto_hablado"] == "Terminó la tarea programada «Correo». Te dejé el resultado en la Bandeja."
    failed, keep = cd.presentation(dict(row, outcome="failed", error="Traceback secreto"))
    assert keep and "secreto" not in failed["texto_hablado"] and "no pudo terminar" in failed["texto_hablado"]


# ── Delivery through Core ─────────────────────────────────────────────────


@pytest.fixture
def deliver(core, turn, store, engine, monkeypatch):
    """Core with this store; ``deliver(job_id, text)`` writes a run and lets Core deliver it once."""
    turn._conversation_lock = asyncio.Lock()
    monkeypatch.setattr(core.server, "_cron_deliveries", store)
    monkeypatch.setattr(core.server, "_automation_runtime", None)
    announced = []
    monkeypatch.setattr(core.server, "_queue_inbox_announcement", lambda kind="": announced.append(kind))

    def run(job_id="abc123", text=REMINDER, **kwargs):
        if not any(job["id"] == job_id for job in engine.jobs):
            engine.job(job_id, kwargs.get("name", "Revisar el correo"))
        engine.run(job_id, text, **kwargs)

        async def scenario():
            for row_id in store.sync(engine.root):
                await core.server._run_cron_delivery(row_id)

        asyncio.run(scenario())
        return store._rows("job_id=?", (job_id,))[-1]

    return SimpleNamespace(run=run, agent=turn, store=store, engine=engine, announced=announced)


def spoken(agent):
    return [response["texto_hablado"] for response in agent.responses]


def test_a_fresh_reminder_is_told_once_while_iris_is_visible(core, deliver):
    core.surface()
    row = deliver.run()
    assert spoken(deliver.agent) == [REMINDER]
    assert (row["delivery"], row["inbox_status"]) == ("delivered", "read")
    assert ("IRIS", REMINDER) in deliver.agent.memory.recalled  # the chat history keeps it
    assert deliver.agent._current_turn_task is None and "cron" in deliver.announced

    async def again():
        for row_id in deliver.store.sync(deliver.engine.root):
            await core.server._run_cron_delivery(row_id)
        await core.server._deliver_cron_output(row["id"])  # a repeated hand-out

    asyncio.run(again())
    assert spoken(deliver.agent) == [REMINDER]  # never twice


def test_only_the_companion_visible_is_enough(core, deliver):
    core.surface(role="desktop_companion")
    deliver.run()
    assert spoken(deliver.agent) == [REMINDER]


@pytest.mark.parametrize("surface", ["none", "hidden", "lan"])
def test_without_a_visible_iris_window_on_this_pc_it_waits_in_the_bandeja(core, deliver, surface):
    if surface == "hidden":
        core.surface(visible=False)
    elif surface == "lan":
        core.surface("192.168.1.20")
    row = deliver.run()
    assert spoken(deliver.agent) == []
    assert (row["delivery"], row["reason"], row["inbox_status"]) == ("inbox", "away", "pending")


def test_blocked_notices_in_permisos_keep_it_in_the_bandeja(core, deliver):
    core.surface()
    core.store.set_mode("notifications.proactive", "deny")
    row = deliver.run()
    assert spoken(deliver.agent) == [] and (row["delivery"], row["reason"]) == ("inbox", "blocked")


def test_no_molestar_keeps_it_in_the_bandeja(core, deliver, monkeypatch):
    core.surface()
    automations = SimpleNamespace(inbox_preferences=lambda: SimpleNamespace(quiet_until=time.time() + 600))
    monkeypatch.setattr(core.server, "_automation_runtime", SimpleNamespace(store=lambda: automations))
    row = deliver.run()
    assert spoken(deliver.agent) == [] and (row["delivery"], row["reason"]) == ("inbox", "quiet")


def test_a_result_from_while_iris_was_closed_is_read_later_not_said_out_of_the_blue(core, deliver):
    core.surface()
    row = deliver.run(age_s=cd.FRESH_S + 60)
    assert spoken(deliver.agent) == [] and (row["delivery"], row["reason"]) == ("inbox", "stale")


def test_a_failure_is_announced_in_a_fixed_sentence_and_its_detail_waits(core, deliver):
    core.surface()
    row = deliver.run("fail1", "", name="Informe", failed_error="RuntimeError: clave sk-secreta inválida")
    assert spoken(deliver.agent) == ["La tarea programada «Informe» no pudo terminar. Te dejé el detalle en la Bandeja."]
    assert (row["delivery"], row["reason"], row["inbox_status"]) == ("inbox", "failed", "pending")
    assert "sk-secreta" in row["error"]  # readable in the Bandeja, never spoken


def test_a_long_result_is_announced_and_read_in_the_bandeja(core, deliver):
    core.surface()
    row = deliver.run("news1", "Noticias. " * 100, name="Noticias de la mañana")
    assert spoken(deliver.agent) == ["Terminó la tarea programada «Noticias de la mañana». Te dejé el resultado en la Bandeja."]
    assert (row["delivery"], row["reason"], row["inbox_status"]) == ("inbox", "long", "pending")


def test_a_window_hidden_while_the_audio_is_made_keeps_it_untold(core, deliver, monkeypatch):
    face = core.surface()
    original = deliver.agent._respond

    async def hide_then_respond(response, *, still_relevant=None):
        core.server._surface_registry.register_ready(face, {"role": "face", "visible": False, "capabilities": {}})
        return await original(response, still_relevant=still_relevant)

    monkeypatch.setattr(deliver.agent, "_respond", hide_then_respond)
    row = deliver.run()
    assert spoken(deliver.agent) == [] and (row["delivery"], row["reason"]) == ("inbox", "away")


def test_detener_during_the_reminder_keeps_it_and_the_loop_goes_on(core, deliver, monkeypatch):
    core.surface()

    async def stopped(response, *, still_relevant=None):
        deliver.agent._current_turn_task.cancel()  # what «Detener» does to the turn in progress
        await asyncio.sleep(0)

    monkeypatch.setattr(deliver.agent, "_respond", stopped)
    row = deliver.run()
    assert (row["delivery"], row["reason"], row["inbox_status"]) == ("inbox", "stopped", "pending")


def test_the_next_message_tells_the_model_once_what_iris_already_said(core, deliver):
    face = core.surface()
    deliver.run()
    asyncio.run(core.server._handle_user_text_unlocked(face, "Gracias, ya lo reviso"))
    asyncio.run(core.server._handle_user_text_unlocked(face, "¿Y qué más?"))
    first, second = [thought["text"] for thought in deliver.agent.thoughts]
    assert first.startswith("[IRIS OS · aviso, no es un mensaje del usuario:") and REMINDER in first
    assert first.endswith("\nGracias, ya lo reviso") and second == "¿Y qué más?"


def test_core_waits_for_an_agent_before_handing_a_result_out(core, deliver, monkeypatch):
    monkeypatch.setattr(core.server.app.state, "agent", None, raising=False)
    core.surface()
    row = deliver.run()
    assert row["delivery"] == "pending"  # the next pass tells it


# ── End to end: Core's loop over an engine home ───────────────────────────


def test_a_run_document_appearing_is_told_once_across_scans_and_a_restart(core, turn, engine, tmp_path, monkeypatch):
    """Core's own loop: baseline, a reminder written by the engine, several scans, a restart."""
    turn._conversation_lock = asyncio.Lock()
    core.surface()
    engine.job("abc123", "Revisar el correo")
    engine.run("abc123", "Un resultado de antes de esta versión", stamp="2026-12-10_08-00-00")
    monkeypatch.setattr("core.hermes_cron._hermes_home", lambda: engine.root)
    monkeypatch.setattr(core.server, "get_iris_home", lambda: tmp_path / "iris")
    monkeypatch.setattr(core.server, "CRON_SCAN_EVERY_S", 0.01)
    monkeypatch.setattr(core.server, "_automation_runtime", None)
    monkeypatch.setattr(core.server, "_queue_inbox_announcement", lambda kind="": None)
    monkeypatch.setattr(core.server, "_cron_deliveries", None)

    async def scans(count, write=None):
        loop = asyncio.create_task(core.server.run_cron_deliveries())
        for step in range(count):
            await asyncio.sleep(0.03)
            if write and step == 2:
                write()
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)

    asyncio.run(scans(10, write=lambda: engine.run("abc123", REMINDER)))
    assert spoken(turn) == [REMINDER]
    asyncio.run(scans(10))  # Core starts again: nothing is told twice, the old result never
    assert spoken(turn) == [REMINDER]
    service = InboxService(store=lambda: None, store_problem=lambda: "", cron=lambda: core.server._cron_deliveries)
    [item] = service.snapshot()["items"]
    assert item["text"] == REMINDER and item["delivery"]["status"] == "read"
