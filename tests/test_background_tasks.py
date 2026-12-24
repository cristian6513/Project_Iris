"""Background tasks: Iris leaves long work running and keeps talking.

The runtime is driven with a fake runs transport and a controlled clock.
Core's real turn handler runs with the camera tests' sockets and agent, and the
delegated run is held by a flag the test releases, so the order of events is
fixed by the test rather than by timing.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core import background_tasks as bt
from core.inbox_api import InboxService
from core.inbox_contracts import from_background
from tests import test_f03b_vision_snapshot as camera

core, turn, Agent = camera.core, camera.turn, camera.Agent
ROOT = Path(__file__).resolve().parents[1]
CODE = re.compile(r"código de tarea «([^»]+)»")


class FakeRuns:
    """``HermesRunsTransport`` as Core uses it; called from worker threads."""

    def __init__(self):
        self.submits, self.stops, self.outcomes = [], [], []
        self.state = {"status": "running"}
        self.scope = "scope-1"
        self.keys = {"supported": True, "durable": True, "retention_s": 86_400.0}
        self.lock = threading.Lock()

    def idempotency(self, destination):
        return dict(self.keys)

    def resolve(self, profile):
        return SimpleNamespace(profile=profile, scope=self.scope, base_url="", prefix="", token="")

    def submit(self, destination, body, key):
        self.submits.append((body, key))
        return self.outcomes.pop(0) if self.outcomes else {"outcome": "accepted", "run_id": "run_1"}

    def status(self, destination, run_id):
        with self.lock:
            return dict(self.state)

    def set(self, **state):
        with self.lock:
            self.state = state

    def stop(self, destination, run_id):
        self.stops.append(run_id)
        return True


@pytest.fixture
def runtime(tmp_path):
    clock = SimpleNamespace(now=1000.0)
    calls = SimpleNamespace(changed=0, finished=[])
    runs = FakeRuns()

    def finished(task_id):
        calls.finished.append(task_id)

    def changed():
        calls.changed += 1

    made = bt.BackgroundTaskRuntime(bt.BackgroundTaskStore(tmp_path / "bg.db"), runs, clock=lambda: clock.now,
                                    changed=changed, finished=finished)
    return SimpleNamespace(rt=made, runs=runs, clock=clock, calls=calls, store=made.store, path=tmp_path / "bg.db")


def offer(text="Busca las noticias más importantes de hoy"):
    return bt.LaunchOffers().open(epoch=1, route_token="default:0", profile="", session_id="s", request=text)


def launch(env, title="revisar noticias", task="Busca las noticias más importantes de hoy en español."):
    return asyncio.run(env.rt.launch(offer(), title=title, task=task))


def poll(env):
    asyncio.run(env.rt.poll_once())


# ── Offer and launch ─────────────────────────────────────────────────────


def test_an_offer_serves_its_turn_once():
    offers = bt.LaunchOffers()
    first = offers.open(epoch=1, route_token="t", profile="", session_id="s", request="hola")
    assert offers.claim("inventado-1234567890") == (None, "invalid_turn")
    assert offers.claim(first.token) == (first, "")
    assert offers.claim(first.token) == (None, "used")
    second = offers.open(epoch=2, route_token="t", profile="", session_id="s", request="otra")
    assert first.closed == "replaced" and offers.claim(first.token) == (None, "invalid_turn")
    offers.close(second)
    assert offers.claim(second.token) == (None, "invalid_turn")
    # QA31: the code rides in the turn's message (core.turn_codes), never in this context.
    assert "una sola vez" in bt.launch_context(second, "x") and second.token not in bt.launch_context(second, "x")
    assert bt.launch_context(first, "x") == bt.launch_context(second, "x")  # the same text every turn


def test_the_offer_carries_the_whole_procedure_and_a_code_argparse_accepts(tmp_path):
    """Real-Hermes test 2026-10-27: offers that were optional or sent the model to the reference first
    were passed over for browsing in the turn itself."""
    offer = bt.LaunchOffers().open(epoch=1, route_token="t", profile="", session_id="s", request="noticias")
    script = (tmp_path / "skills" / "iris-os" / "scripts" / "background_task.py").as_posix()
    text = bt.launch_context(offer, script)
    assert CODE.search(text) is None and "al final del mensaje actual del usuario" in text
    assert (f"python \"{script}\" --turn <código de tarea del mensaje actual> --payload-file" in text
            and "write_file" in text)
    assert text.startswith("REGLA DE ESTE TURNO") and "browser_exec" in text and "detente" in text
    assert '"started"' in text and '"unconfirmed"' in text
    assert re.fullmatch(r"[0-9a-f]{32}", offer.token)  # never "-…", which argparse takes for an option


def test_started_only_after_hermes_accepts_with_the_task_id_as_its_key(runtime):
    answer = launch(runtime)
    assert answer["status"] == "started" and answer["title"] == "revisar noticias"
    [(body, key)] = runtime.runs.submits
    assert key == answer["task_id"] and body["instructions"] == bt.WORKER_INSTRUCTIONS
    assert "Busca las noticias" in body["input"] and "Petición original del usuario" in body["input"]
    row = runtime.store.get(key)
    assert row["state"] == "running" and row["run_id"] == "run_1" and row["delivery"] == "none"
    assert runtime.calls.changed == 1


def test_a_rejected_launch_promises_nothing_and_leaves_nothing_to_deliver(runtime):
    runtime.runs.outcomes = [{"outcome": "rejected", "error": "HTTP 400"}]
    assert launch(runtime)["status"] == "rejected"
    assert runtime.store.active() == [] and runtime.store.pending_deliveries() == []
    assert runtime.store.inbox_rows() == []  # it never started: no record to read later


def test_an_unconfirmed_start_keeps_its_place_and_is_settled_with_the_same_key(runtime):
    """Codex B02: Hermes may hold the run although both answers were lost."""
    runtime.runs.outcomes = [{"outcome": "lost"}, {"outcome": "lost"}]
    answer = launch(runtime)
    assert answer["status"] == "unconfirmed" and "puede estar en marcha" in answer["message"]
    task_id = answer["task_id"]
    assert runtime.store.get(task_id)["state"] == "uncertain"
    assert launch(runtime, title="otra investigación")["status"] == "busy"  # its place is kept
    runtime.runs.outcomes = [{"outcome": "lost"}]
    poll(runtime)
    assert runtime.store.get(task_id)["state"] == "uncertain"
    poll(runtime)  # Hermes replays the run it holds under that key
    assert runtime.store.get(task_id)["state"] == "running" and runtime.store.get(task_id)["run_id"] == "run_1"
    assert {key for _, key in runtime.runs.submits} == {task_id}
    assert all(body == runtime.runs.submits[0][0] for body, _ in runtime.runs.submits)  # same request


@pytest.mark.parametrize("ending", ["deadline", "cancel"])
def test_an_unconfirmed_start_keeps_its_place_until_the_user_releases_it(runtime, ending):
    """Codex B02: no post after a cancel or past the limit, and time alone frees nothing."""
    runtime.runs.outcomes = [{"outcome": "lost"}] * 2
    task_id = launch(runtime)["task_id"]
    posts = len(runtime.runs.submits)
    if ending == "cancel":
        assert asyncio.run(runtime.rt.cancel(task_id)) is True
        assert runtime.rt.snapshot()[0]["state"] == "stopping"  # shown as cancelling, not finished
    else:
        runtime.clock.now += 601
    poll(runtime)
    assert runtime.rt.snapshot()[0]["state"] == "unresolved"
    runtime.clock.now += 10 * 86_400  # days later: still unknown, still holding its place
    poll(runtime)
    assert len(runtime.runs.submits) == posts  # a new post could create work the user withdrew
    assert runtime.store.get(task_id)["state"] == "uncertain" and runtime.calls.finished == []
    assert launch(runtime, title="otra investigación")["status"] == "busy"
    assert asyncio.run(runtime.rt.release(task_id)) is True  # the user decides, knowingly
    row = runtime.store.get(task_id)
    if ending == "cancel":
        assert row["state"] == "cancelled" and row["error"] == bt.UNKNOWN_CANCEL
        assert "no pude detenerla" in bt.outcome_text(row)
    else:
        assert row["state"] == "interrupted" and row["error"] == bt.UNKNOWN_START
    assert runtime.calls.finished == [task_id] and runtime.runs.stops == []
    assert launch(runtime, title="otra investigación")["status"] == "started"


def test_only_an_unresolved_start_can_be_released(runtime):
    running = launch(runtime)["task_id"]
    assert asyncio.run(runtime.rt.release(running)) is False and runtime.store.get(running)["state"] == "running"
    assert asyncio.run(runtime.rt.release("f" * 32)) is False


def test_without_durable_run_keys_nothing_is_launched(runtime):
    runtime.runs.keys = {"supported": True, "durable": False, "retention_s": 0}
    assert launch(runtime)["status"] == "no_idempotency" and runtime.runs.submits == []


def test_a_lost_answer_is_retried_with_the_same_key_never_as_a_second_task(runtime):
    runtime.runs.outcomes = [{"outcome": "lost"}, {"outcome": "accepted", "run_id": "run_1", "replayed": True}]
    assert launch(runtime)["status"] == "started"
    assert len({key for _, key in runtime.runs.submits}) == 1


def test_one_task_at_a_time_and_bounded_input(runtime):
    assert launch(runtime)["status"] == "started"
    busy = launch(runtime)
    assert busy["status"] == "busy" and busy["title"] == "revisar noticias"
    assert asyncio.run(runtime.rt.launch(offer(), title="  ", task="hola"))["status"] == "invalid"
    assert len(runtime.runs.submits) == 1


def test_the_indicator_sees_titles_never_requests_or_results(runtime):
    task_id = launch(runtime)["task_id"]
    assert runtime.rt.snapshot() == [{"id": task_id, "title": "revisar noticias", "state": "running",
                                      "created_at": 1000.0}]


# ── Following the run ────────────────────────────────────────────────────


def test_a_completed_run_becomes_one_pending_delivery(runtime):
    task_id = launch(runtime)["task_id"]
    poll(runtime)
    assert runtime.calls.finished == [] and runtime.store.get(task_id)["state"] == "running"
    runtime.runs.set(status="completed", output={"texto_hablado": "Tres noticias: A, B y C."})
    poll(runtime)
    poll(runtime)  # an ended task is not followed again
    row = runtime.store.get(task_id)
    assert row["state"] == "completed" and row["result"] == "Tres noticias: A, B y C." and row["delivery"] == "pending"
    assert runtime.calls.finished == [task_id] and runtime.rt.snapshot() == []


def test_cancel_asks_hermes_to_stop_and_the_user_decision_stands(runtime):
    task_id = launch(runtime)["task_id"]
    assert asyncio.run(runtime.rt.cancel(task_id)) is True
    assert runtime.runs.stops == ["run_1"] and runtime.store.get(task_id)["state"] == "stopping"
    runtime.runs.set(status="completed", output="tarde")  # it ended before the stop took effect
    poll(runtime)
    assert runtime.store.get(task_id)["state"] == "cancelled"
    assert bt.outcome_text(runtime.store.get(task_id)) == "Cancelaste la tarea «revisar noticias»."
    assert asyncio.run(runtime.rt.cancel(task_id)) is False


def test_a_stop_hermes_never_confirms_ends_after_its_grace(runtime):
    task_id = launch(runtime)["task_id"]
    asyncio.run(runtime.rt.cancel(task_id))
    runtime.clock.now += bt.STOP_GRACE_S + 1
    poll(runtime)
    assert runtime.store.get(task_id)["state"] == "cancelled"


def test_the_deadline_stops_a_long_task_but_a_finished_answer_still_counts(runtime):
    task_id = launch(runtime)["task_id"]
    runtime.clock.now += 601
    poll(runtime)
    assert runtime.runs.stops == ["run_1"] and runtime.store.get(task_id)["state"] == "stopping"
    runtime.runs.set(status="cancelled")
    poll(runtime)
    assert runtime.store.get(task_id)["state"] == "timed_out"
    runtime.runs.set(status="running")
    second = launch(runtime)["task_id"]
    runtime.clock.now += 601
    poll(runtime)
    runtime.runs.set(status="completed", output="Listo justo a tiempo.")
    poll(runtime)
    assert runtime.store.get(second)["state"] == "completed"


def test_a_run_waiting_for_an_approval_is_stopped_and_reported(runtime):
    task_id = launch(runtime)["task_id"]
    runtime.runs.set(status="waiting_for_approval")
    poll(runtime)
    assert runtime.runs.stops == ["run_1"]
    runtime.runs.set(status="cancelled")
    poll(runtime)
    row = runtime.store.get(task_id)
    assert row["state"] == "failed" and "aprobación" in row["error"]


def test_a_run_hermes_forgot_or_another_destination_is_interrupted(runtime):
    task_id = launch(runtime)["task_id"]
    runtime.runs.set(status="lost")
    for _ in range(bt.LOST_POLLS - 1):
        poll(runtime)
        assert runtime.store.get(task_id)["state"] == "running"
    poll(runtime)
    assert runtime.store.get(task_id)["state"] == "interrupted"
    other = launch(runtime)["task_id"]
    runtime.runs.scope = "otra-credencial"
    poll(runtime)
    assert runtime.store.get(other)["state"] == "interrupted" and runtime.runs.stops == []


# ── Restart and single delivery ──────────────────────────────────────────


def test_a_restart_recovers_without_repeating_a_task_or_an_announcement(runtime):
    running = launch(runtime)["task_id"]
    runtime.store.create({"id": "b" * 32, "created_at": 1000.0, "updated_at": 1000.0, "deadline": 1600.0,
                          "title": "ya dicha", "request": "r", "task": "t", "profile": "", "session_id": "s",
                          "scope": "scope-1", "state": "completed", "result": "x", "delivery": "presenting"})
    later = SimpleNamespace(finished=[])
    again = bt.BackgroundTaskRuntime(bt.BackgroundTaskStore(runtime.path), runtime.runs,
                                     clock=lambda: runtime.clock.now, finished=later.finished.append)
    asyncio.run(again.recover())
    assert again.store.get("b" * 32)["delivery"] == "inbox"  # maybe spoken already: kept, not repeated
    assert again.store.get(running)["state"] == "running" and len(runtime.runs.submits) == 1
    assert later.finished == []
    runtime.runs.set(status="completed", output="hecho")
    asyncio.run(again.poll_once())
    assert later.finished == [running]
    assert again.store.claim_delivery(running)["id"] == running
    assert again.store.claim_delivery(running) is None  # a repeated hand-out never presents twice
    assert again.store.settle_delivery(running, "delivered") is True
    assert again.store.settle_delivery(running, "inbox") is False


def test_a_task_launching_when_iris_closed_is_settled_with_its_key_not_posted_anew(runtime):
    runtime.store.create({"id": "a" * 32, "created_at": 1000.0, "updated_at": 1000.0, "deadline": 1600.0,
                          "title": "a medias", "request": "r", "task": "una tarea larga", "profile": "",
                          "session_id": "s", "scope": "scope-1", "state": "launching"})
    asyncio.run(runtime.rt.recover())
    assert runtime.store.get("a" * 32)["state"] == "uncertain"
    poll(runtime)
    assert runtime.store.get("a" * 32)["state"] == "running" and runtime.runs.submits[-1][1] == "a" * 32
    assert runtime.runs.submits[-1][0] == bt.run_body("una tarea larga", "r")


def test_a_kept_result_is_a_bandeja_item_with_its_own_actions(runtime):
    task_id = launch(runtime)["task_id"]
    runtime.runs.set(status="completed", output="Informe de noticias.")
    poll(runtime)
    runtime.store.claim_delivery(task_id)
    runtime.store.settle_delivery(task_id, "inbox")
    service = InboxService(store=lambda: None, store_problem=lambda: "", background=lambda: runtime.store)
    [item] = service.snapshot()["items"]
    assert item["origin"] == "background" and item["outcome"] == "completed"
    assert item["title"] == "Tarea: revisar noticias" and "Informe de noticias." in item["text"]
    assert "Busca las noticias más importantes de hoy" in item["text"] and service.snapshot()["unread"] == 1
    read = service.act(item["key"], "read", expected_revision=item["delivery"]["revision"])
    assert read["changed"] is True and read["unread"] == 0
    with pytest.raises(HTTPException) as stale:
        service.act(item["key"], "dismiss", expected_revision=item["delivery"]["revision"])
    assert stale.value.status_code == 409
    failed = dict(runtime.store.get(task_id), state="interrupted", error="se reinició")
    assert from_background(profile="default", task=failed).outcome == "failed"


# ── One conversation through Core ────────────────────────────────────────


class Talking(Agent):
    """The model: delegates long work when offered, answers quick questions at once."""

    def __init__(self, server):
        super().__init__()
        self.server, self._conversation_lock, self.launches = server, asyncio.Lock(), []

    async def _think(self, text, images=None, reasoning_effort=None, *, snapshot=None, turn_context="",
                     turn_note="", asked=None):
        await super()._think(text, images, reasoning_effort, snapshot=snapshot, turn_context=turn_context,
                             turn_note=turn_note)
        if text.startswith("[IRIS OS · resultado"):
            return {"texto_hablado": "Ya tengo las noticias: A, B y C.", "emocion": "feliz", "animacion_virtual": "idle"}
        found = CODE.search(turn_note or "")  # the code rides in the turn's message (QA31)
        if "noticias" in text and found:
            answer = await self.server._launch_background_task(
                found.group(1), "revisar noticias", "Busca las noticias más importantes de hoy, en español.")
            self.launches.append(answer)
            if answer["status"] == "started":
                return {"texto_hablado": "Voy a revisarlas; puedes seguir hablando conmigo.", "emocion": "neutral",
                        "animacion_virtual": "idle"}
        return {"texto_hablado": "Son las diez y cuarto.", "emocion": "neutral", "animacion_virtual": "idle"}


@pytest.fixture
def chat(core, turn, monkeypatch, tmp_path):
    runs = FakeRuns()
    events = []

    async def broadcast(event, payload):
        events.append((event, payload))

    monkeypatch.setattr(core.server, "broadcast_to_face", broadcast)
    monkeypatch.setattr(core.server, "_launch_offers", bt.LaunchOffers())
    agent = Talking(core.server)
    monkeypatch.setattr(core.server.app.state, "agent", agent, raising=False)
    core.agent = agent
    rt = bt.BackgroundTaskRuntime(
        bt.BackgroundTaskStore(tmp_path / "bg.db"), runs, poll_s=0.01,
        changed=lambda: None, finished=lambda task_id: core.server._schedule_background_delivery(task_id))
    monkeypatch.setattr(core.server, "_background_runtime", rt)
    face = core.surface()
    return SimpleNamespace(agent=agent, runs=runs, rt=rt, face=face, events=events, server=core.server)


async def settle(server):
    while server._background_deliveries:
        await asyncio.gather(*list(server._background_deliveries))


def spoken(agent):
    return [response["texto_hablado"] for response in agent.responses]


def test_a_second_question_is_answered_before_the_delegated_task_ends(chat):
    async def scenario():
        follow = asyncio.create_task(chat.rt.run())  # Core's follower, polling the held run
        await chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy")
        await chat.server._handle_user_text_unlocked(chat.face, "¿Qué hora es?")
        assert spoken(chat.agent) == ["Voy a revisarlas; puedes seguir hablando conmigo.", "Son las diez y cuarto."]
        assert chat.rt.store.active()[0]["state"] == "running"  # still working while we talked
        chat.runs.set(status="completed", output="Noticias: A, B y C.")  # the run ends now
        for _ in range(200):
            if len(chat.agent.responses) == 3:
                break
            await asyncio.sleep(0.01)
        await settle(chat.server)
        follow.cancel()

    asyncio.run(scenario())
    assert spoken(chat.agent)[2] == "Ya tengo las noticias: A, B y C."
    presentation = chat.agent.thoughts[2]
    assert "Noticias: A, B y C." in presentation["text"] and "No es un mensaje del usuario" in presentation["text"]
    assert "turn_context" not in presentation  # the presenting turn gets no code to delegate again
    assert "turn_note" not in presentation
    assert "Hay una tarea en segundo plano en curso: «revisar noticias»" in chat.agent.thoughts[1]["turn_context"]
    assert CODE.search(chat.agent.thoughts[1].get("turn_note", "")) is None  # no second launch while busy
    assert ("IRIS", "Ya tengo las noticias: A, B y C.") in chat.agent.memory.recalled
    assert not any(role == "user" and text.startswith("[IRIS OS") for role, text in chat.agent.memory.recalled)
    assert chat.rt.store.get(chat.agent.launches[0]["task_id"])["delivery"] == "delivered"


def finished_task(chat, state="completed", result="Noticias: A, B y C.", **fields):
    async def scenario():
        await chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy")
        task_id = chat.agent.launches[-1]["task_id"]
        if state == "cancelled":
            await chat.rt.cancel(task_id)
            chat.runs.set(status="cancelled")
        else:
            chat.runs.set(status=state if state != "timed_out" else "completed", output=result, **fields)
        return task_id

    return asyncio.run(scenario())


def deliver(chat, task_id, times=1):
    async def scenario():
        for _ in range(times):
            await chat.server._deliver_background_task(task_id)

    asyncio.run(scenario())


@pytest.mark.parametrize("profile, session", [(None, "otra"), ("trabajo", "s")], ids=["conversation", "profile"])
def test_a_result_for_another_conversation_or_profile_waits_in_the_bandeja(chat, profile, session):
    task_id = finished_task(chat)
    asyncio.run(chat.rt.poll_once())
    chat.agent.bridge.route_context = lambda: {"profile": profile, "session_id": session, "generation": 1,
                                               "token": f"{profile or 'default'}:1", "api_key": ""}
    chat.rt.store.update(task_id, states=bt.FINISHED, delivery="pending")
    deliver(chat, task_id)
    assert chat.rt.store.get(task_id)["delivery"] == "inbox" and len(chat.agent.responses) == 1
    assert not any(t["text"].startswith("[IRIS OS") for t in chat.agent.thoughts)


def test_no_visible_iris_window_keeps_it_in_the_bandeja(chat):
    task_id = finished_task(chat)
    asyncio.run(chat.rt.poll_once())
    chat.server._disconnect_surface(chat.face)
    chat.rt.store.update(task_id, states=bt.FINISHED, delivery="pending")
    deliver(chat, task_id)
    assert chat.rt.store.get(task_id)["delivery"] == "inbox"


def test_a_repeated_delivery_presents_once(chat):
    task_id = finished_task(chat)

    async def scenario():
        await chat.rt.poll_once()  # schedules the delivery
        await chat.server._deliver_background_task(task_id)  # and a second attempt arrives
        await settle(chat.server)

    asyncio.run(scenario())
    assert spoken(chat.agent).count("Ya tengo las noticias: A, B y C.") == 1


@pytest.mark.parametrize("state, said", [
    ("failed", "No pude terminar la tarea «revisar noticias». El motor de IA informó un error."),
    ("interrupted", "La tarea «revisar noticias» se interrumpió antes de terminar."),
])
def test_failures_are_told_without_asking_the_model(chat, state, said):
    task_id = finished_task(chat, state=state, result="", error="sin red")

    async def scenario():
        await chat.rt.poll_once()
        await settle(chat.server)

    asyncio.run(scenario())
    assert spoken(chat.agent)[-1] == said and len(chat.agent.thoughts) == 1  # Hermes' raw text is not spoken
    row = chat.rt.store.get(task_id)
    assert row["delivery"] == "delivered" and "sin red" in bt.outcome_text(row)  # it stays readable


def test_cancelling_from_the_indicator_is_a_chat_line_and_a_new_message_never_cancels(chat):
    async def scenario():
        await chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy")
        await chat.server._handle_user_text_unlocked(chat.face, "¿Qué hora es?")
        assert chat.runs.stops == [] and chat.rt.store.active()[0]["state"] == "running"
        lan = camera.Socket("192.168.1.20")
        task_id = chat.agent.launches[0]["task_id"]
        await chat.server._handle_face_message(lan, {"type": "background_task_cancel", "payload": {"id": task_id}})
        await settle(chat.server)
        assert chat.runs.stops == []  # another device on the network cannot stop it
        await chat.server._handle_face_message(chat.face, {"type": "background_task_cancel",
                                                           "payload": {"id": task_id}})
        await settle(chat.server)
        chat.runs.set(status="cancelled")
        await chat.rt.poll_once()
        await settle(chat.server)

    asyncio.run(scenario())
    assert chat.runs.stops == ["run_1"]
    assert ("background_task_notice", {"text": "Cancelaste la tarea «revisar noticias»."}) in chat.events
    assert len(chat.agent.responses) == 2  # nothing spoken for the user's own cancellation


def test_after_a_cancel_the_next_turn_knows_nothing_is_running(chat):
    """Real-Hermes test 2026-10-27: the cancel line never reaches the model's history, so it believed
    the task was still running and refused a new one."""
    async def scenario():
        await chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy")
        task_id = chat.agent.launches[0]["task_id"]
        await chat.server._handle_face_message(chat.face, {"type": "background_task_cancel",
                                                           "payload": {"id": task_id}})
        chat.runs.set(status="cancelled")
        await chat.rt.poll_once()
        await settle(chat.server)
        await chat.server._handle_user_text_unlocked(chat.face, "¿Qué hora es?")

    asyncio.run(scenario())
    context = chat.agent.thoughts[-1]["turn_context"]
    assert CODE.search(chat.agent.thoughts[-1]["turn_note"]) is not None
    assert "Hay una tarea en segundo plano en curso" not in context
    assert ("Estado: ahora no hay ninguna tarea en segundo plano en curso. La última, «revisar noticias», "
            "fue cancelada por el usuario.") in context
    # The context alone lost to a history that still said "te avisaré": the ending goes into the
    # history once, at the start of the next message sent to Hermes, never into Iris' memory.
    assert chat.agent.thoughts[-1]["text"] == (
        "[IRIS OS · aviso, no es un mensaje del usuario: la tarea en segundo plano «revisar noticias» fue "
        "cancelada por el usuario.]\n¿Qué hora es?")
    assert not any(text.startswith("[IRIS OS") for _, text in chat.agent.memory.recalled)

    async def again():
        await chat.server._handle_user_text_unlocked(chat.face, "Gracias")

    asyncio.run(again())
    assert chat.agent.thoughts[-1]["text"] == "Gracias"  # once


def test_a_presented_result_needs_no_note_but_one_left_in_the_bandeja_does(tmp_path):
    store = bt.BackgroundTaskStore(tmp_path / "background_tasks.db")
    base = {"created_at": 1.0, "updated_at": 1.0, "deadline": 9.0, "request": "r", "task": "t", "profile": "",
            "session_id": "s", "scope": "x", "state": "completed"}
    store.create({**base, "id": "a", "title": "presentada", "delivery": "delivered", "noted": 1})
    store.create({**base, "id": "b", "title": "en la bandeja", "delivery": "inbox"})
    store.create({**base, "id": "c", "title": "por presentar", "delivery": "none"})
    store.create({**base, "id": "d", "title": "otra conversación", "delivery": "inbox", "session_id": "t"})
    assert [task["id"] for task in store.unnoted(profile="", session_id="s")] == ["b"]
    assert bt.history_note(store.unnoted(profile="", session_id="s")) == (
        "[IRIS OS · aviso, no es un mensaje del usuario: la tarea en segundo plano «en la bandeja» terminó y su "
        "resultado quedó en la Bandeja de IRIS OS.]")
    store.mark_noted(["b"])
    assert store.unnoted(profile="", session_id="s") == []


def test_the_status_line_names_a_result_left_in_the_bandeja():
    task = {"title": "revisar noticias", "state": "completed", "delivery": "inbox"}
    assert "terminó y su resultado quedó en la Bandeja de IRIS OS." in bt.previous_context(task)
    for state in bt.FINISHED:
        assert bt.ENDINGS[state] in bt.previous_context({**task, "state": state, "delivery": "delivered"})


def test_a_turn_from_the_network_gets_no_offer(chat):
    asyncio.run(chat.server._handle_user_text_unlocked(camera.Socket("192.168.1.20"),
                                                       "Busca las noticias más importantes de hoy"))
    assert "turn_context" not in chat.agent.thoughts[0] and chat.runs.submits == []


def test_a_code_from_a_finished_turn_or_another_conversation_starts_nothing(chat):
    asyncio.run(chat.server._handle_user_text_unlocked(chat.face, "Dime algo corto"))
    token = CODE.search(chat.agent.thoughts[0]["turn_note"]).group(1)
    late = asyncio.run(chat.server._launch_background_task(token, "x", "Una tarea cualquiera de prueba."))
    assert late["status"] == "invalid_turn" and chat.runs.submits == []


def test_every_local_turn_brings_fresh_codes_in_its_own_message_and_older_ones_fail(chat, caplog):
    """QA31: the second and third turns' codes reached only the system message, and the model reused the
    first turn's from the history. Each turn's codes now ride in its message, after the user's words."""
    caplog.set_level("INFO", logger="IRIS.websocket")
    look = re.compile(r"código de turno «([0-9a-f]{32})»")
    # No keyword capture: a turn that already took its own image is offered no code to look.
    texts = ["Dame tu opinión sincera", "Cuéntame algo más", "¿Qué hora es?"]

    async def scenario():
        for text in texts:
            await chat.server._handle_user_text_unlocked(chat.face, text)

    asyncio.run(scenario())
    thoughts = chat.agent.thoughts[-3:]
    looks = [look.search(t["turn_note"]).group(1) for t in thoughts]
    tasks = [CODE.search(t["turn_note"]).group(1) for t in thoughts]
    assert len(set(looks)) == len(set(tasks)) == 3 and not set(looks) & set(tasks)
    assert [t["text"] for t in thoughts] == texts  # the user's words travel apart from the note
    contexts = [t["turn_context"] for t in thoughts]
    assert contexts[0] == contexts[1] == contexts[2]  # the same system context every turn: cacheable
    assert not any(code in contexts[0] for code in looks + tasks)
    # An earlier turn's codes are refused, with a message that points at the current one.
    stale_look = asyncio.run(chat.server._run_visual_request(looks[0], "camera"))
    stale_task = asyncio.run(chat.server._launch_background_task(tasks[1], "x", "Una tarea cualquiera de prueba."))
    assert stale_look["status"] == stale_task["status"] == "invalid_turn" and chat.runs.submits == []
    assert "cada mensaje del usuario trae el suyo al final" in stale_look["message"]
    assert "cada mensaje del usuario trae el suyo al final" in stale_task["message"]
    # Neither the chat nor IRIS' memory ever holds a note.
    shown = json.dumps([chat.events, chat.face.sent], ensure_ascii=False, default=str)
    assert "códigos de este mensaje" not in shown and not any(code in shown for code in looks + tasks)
    assert [text for role, text in chat.agent.memory.recalled if role == "user"][-3:] == texts
    # The log tells later whether a turn was offered anything, never with the codes.
    offers = [r.getMessage() for r in caplog.records if "offers:" in r.getMessage()]
    assert len(offers) == 3 and all(o.endswith("offers: look=camera, background task=yes") for o in offers)
    assert not any(code in caplog.text for code in looks + tasks)


# ── Endpoint, script and packaging ───────────────────────────────────────


def test_the_endpoint_is_loopback_only_and_strict():
    from core import websocket_server as server

    body = server.BackgroundTaskBody(turn="x" * 24, title="t", task="tarea de prueba")
    with pytest.raises(HTTPException) as refused:
        asyncio.run(server.background_task_launch(body, SimpleNamespace(client=SimpleNamespace(host="10.0.0.5"))))
    assert refused.value.status_code == 403
    with pytest.raises(ValueError):
        server.BackgroundTaskBody(turn="x" * 24, title="t", task="tarea", run_id="otro")


def run_script(*args, port=None, payload=None, tmp_path=None):
    import os

    script = ROOT / ".hermes" / "skills" / "iris-os" / "scripts" / "background_task.py"
    path = tmp_path / "tarea.json"
    path.write_text(json.dumps(payload or {"title": "revisar noticias", "task": "Busca noticias."}), "utf-8")
    env = {**os.environ, **({"IRIS_WEBSOCKET_PORT": str(port)} if port else {})}
    return subprocess.run([sys.executable, "-I", "-X", "utf8", str(script), *args, "--payload-file", str(path)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, env=env)


def test_the_script_posts_the_task_and_prints_whether_it_started(tmp_path):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen = {}

    class Core(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen["path"] = self.path
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            body = json.dumps(bt.result("started", task_id="c" * 32, title="revisar noticias")).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Core)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        done = run_script("--turn", "a" * 24, port=server.server_address[1], tmp_path=tmp_path)
    finally:
        server.shutdown()
    assert seen == {"path": "/api/background-tasks", "body": {
        "schema": "iris.background-task/v1", "turn": "a" * 24, "title": "revisar noticias", "task": "Busca noticias."}}
    assert done.returncode == 0 and json.loads(done.stdout)["status"] == "started"


def test_the_script_refuses_a_bad_code_or_extra_fields_without_calling_core(tmp_path):
    bad = run_script("--turn", "x; rm -rf /", tmp_path=tmp_path)
    assert bad.returncode == 1 and "no es válido" in bad.stdout
    extra = run_script("--turn", "a" * 24, payload={"title": "t", "task": "x", "run": "y"}, tmp_path=tmp_path)
    assert extra.returncode == 1 and "solo «title» y «task»" in extra.stdout


def test_the_script_and_its_reference_ship_with_the_skill():
    from scripts import runtime_layout

    text = (ROOT / "pyproject.toml").read_text("utf-8")
    for name in ("scripts/background_task.py", "references/background.md"):
        assert f"iris-os/hermes-skills/iris-os/{name}" in runtime_layout._SKILL_FILES
        assert f".hermes/skills/iris-os/{name}" in text


# ── Codex review 2026-10-27 (B01–B04), kept as regressions ───────────────


def test_a_cancel_accepted_during_a_status_read_wins_over_that_answer(runtime, monkeypatch):
    """B03: the end is decided on the row as it is, not as it was when the status was asked."""
    task_id = launch(runtime)["task_id"]

    async def scenario():
        entered, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()

        def status(destination, run_id):
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)
            return {"status": "completed", "output": "Un resultado de antes de cancelar."}

        monkeypatch.setattr(runtime.runs, "status", status)
        polling = asyncio.create_task(runtime.rt.poll_once())
        try:
            await asyncio.wait_for(entered.wait(), 3)
            assert await runtime.rt.cancel(task_id)
        finally:
            release.set()
        await asyncio.wait_for(polling, 3)

    asyncio.run(scenario())
    row = runtime.store.get(task_id)
    assert row["state"] == "cancelled" and row["result"] == ""


async def ready_to_deliver(chat, state="completed", **fields):
    chat.rt._finished = lambda task_id: None  # the test hands the delivery out itself
    await chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy")
    task_id = chat.agent.launches[-1]["task_id"]
    chat.runs.set(status=state, output="Noticias: A, B y C.", **fields)
    await chat.rt.poll_once()
    return task_id


@pytest.mark.parametrize("change", ["conversation", "profile", "hidden"])
def test_a_presentation_whose_place_changed_while_the_model_answered_goes_to_the_bandeja(chat, monkeypatch,
                                                                                       change):
    """B01: the destination is checked again after the model and before anything is said."""
    async def scenario():
        task_id = await ready_to_deliver(chat)
        entered, release = asyncio.Event(), asyncio.Event()
        original = chat.agent._think

        async def held(text, *args, **kwargs):
            if text.startswith("[IRIS OS · resultado"):
                entered.set()
                await release.wait()
            return await original(text, *args, **kwargs)

        monkeypatch.setattr(chat.agent, "_think", held)
        delivery = asyncio.create_task(chat.server._deliver_background_task(task_id))
        await asyncio.wait_for(entered.wait(), 3)
        if change == "hidden":
            chat.server._disconnect_surface(chat.face)
        else:
            chat.agent._session_id = "otra"
            monkeypatch.setattr(chat.agent.bridge, "route_context", lambda: {
                "profile": "trabajo" if change == "profile" else None, "session_id": "otra", "generation": 1,
                "token": "otra-ruta", "api_key": ""})
        release.set()
        await asyncio.wait_for(delivery, 3)
        return task_id

    task_id = asyncio.run(scenario())
    assert len(chat.agent.responses) == 1  # only the launch answer: nothing said elsewhere
    assert chat.rt.store.get(task_id)["delivery"] == "inbox"
    assert not any(text == "Ya tengo las noticias: A, B y C." for _, text in chat.agent.memory.recalled)


def bandeja(chat):
    return InboxService(store=lambda: None, store_problem=lambda: "", background=lambda: chat.rt.store).snapshot()


def test_an_empty_presentation_keeps_the_result_unread_in_the_bandeja(chat, monkeypatch):
    """B04: saying nothing is not presenting."""
    async def scenario():
        task_id = await ready_to_deliver(chat)

        async def empty(*args, **kwargs):
            return {"texto_hablado": "", "emocion": "neutral", "animacion_virtual": "idle"}

        monkeypatch.setattr(chat.agent, "_think", empty)
        await chat.server._deliver_background_task(task_id)
        return task_id

    task_id = asyncio.run(scenario())
    [item] = [item for item in bandeja(chat)["items"] if task_id in item["key"]]
    assert item["delivery"]["status"] == "pending" and "Noticias: A, B y C." in item["text"]


def test_a_failure_detail_is_readable_in_the_bandeja_and_a_presented_result_stays_there_as_read(chat):
    """B04: the Bandeja is the record; read items are never announced again."""
    async def scenario():
        failed = await ready_to_deliver(chat, state="failed", error="detalle-de-diagnostico")
        await chat.server._deliver_background_task(failed)
        chat.runs.set(status="running")
        done = await ready_to_deliver(chat)
        await chat.server._deliver_background_task(done)
        return failed, done

    failed, done = asyncio.run(scenario())
    view = bandeja(chat)
    by_id = {item["source_id"]: item for item in view["items"]}
    assert "detalle-de-diagnostico" in by_id[failed]["text"]
    assert "detalle-de-diagnostico" not in " ".join(r["texto_hablado"] for r in chat.agent.responses)
    assert by_id[done]["delivery"]["status"] == "read" and "Noticias: A, B y C." in by_id[done]["text"]
    assert view["unread"] == 0  # both were told: nothing to announce again


# ── Codex recheck 2026-10-27: after the audio, and an uncertain start's real run ──


@pytest.mark.parametrize("change", ["conversation", "profile", "hidden", "unchanged"])
def test_the_destination_is_checked_again_after_the_audio_is_generated(chat, monkeypatch, change):
    """B01: IRISAgent._respond itself runs; only its device and network outputs are replaced."""
    from types import MethodType

    from core import agent as agent_module

    async def scenario():
        task_id = await ready_to_deliver(chat)
        entered, release = asyncio.Event(), asyncio.Event()
        events, played = [], []

        async def speak(text, **kwargs):
            entered.set()
            await release.wait()
            return b"audio-sintetico", []

        async def play(audio):
            played.append(audio)

        def recorder(kind):
            async def record(*args, **kwargs):
                events.append(kind)
            return record

        for name in ("send_emotion", "send_animation", "send_speech_start", "send_subtitle",
                     "send_speech_end", "send_status"):
            monkeypatch.setattr(agent_module, name, recorder(name))
        monkeypatch.setattr(agent_module, "audio_clients_connected", lambda: 0)
        chat.agent._speak_lock = asyncio.Lock()
        chat.agent.tts = SimpleNamespace(speak=speak, play_audio=play)
        monkeypatch.setattr(chat.agent, "_respond", MethodType(agent_module.IRISAgent._respond, chat.agent))
        delivery = asyncio.create_task(chat.server._deliver_background_task(task_id))
        await asyncio.wait_for(entered.wait(), 3)
        if change == "hidden":
            chat.server._disconnect_surface(chat.face)
        elif change != "unchanged":
            monkeypatch.setattr(chat.agent.bridge, "route_context", lambda: {
                "profile": "trabajo" if change == "profile" else None, "session_id": "otra", "generation": 1,
                "token": "otra-ruta", "api_key": ""})
        release.set()
        await asyncio.wait_for(delivery, 3)
        return task_id, events, played

    task_id, events, played = asyncio.run(scenario())
    if change == "unchanged":
        assert played and "send_speech_start" in events
        assert chat.rt.store.get(task_id)["delivery"] == "delivered"
    else:
        assert not played and "send_speech_start" not in events and "send_subtitle" not in events
        assert chat.rt.store.get(task_id)["delivery"] == "inbox"


@pytest.mark.parametrize("ending", ["cancel", "deadline", "reconcile_then_cancel"])
def test_an_uncertain_start_that_hermes_is_running_is_never_abandoned(runtime, monkeypatch, ending):
    """B02: Hermes accepted the run and both answers were lost; at most one run ever runs."""
    backend, posts = {}, {}

    def submit(destination, body, key):
        posts[key] = posts.get(key, 0) + 1
        backend.setdefault(key, {"run_id": f"run-{len(backend) + 1}", "state": "running"})
        if len(backend) == 1 and posts[key] <= 2:
            return {"outcome": "lost"}
        return {"outcome": "accepted", "run_id": backend[key]["run_id"]}

    def stop(destination, run_id):
        runtime.runs.stops.append(run_id)
        for job in backend.values():
            if job["run_id"] == run_id:
                job["state"] = "cancelled"
        return True

    def status(destination, run_id):
        return next({"status": job["state"]} for job in backend.values() if job["run_id"] == run_id)

    monkeypatch.setattr(runtime.runs, "submit", submit)
    monkeypatch.setattr(runtime.runs, "stop", stop)
    monkeypatch.setattr(runtime.runs, "status", status)

    async def scenario():
        first = await runtime.rt.launch(offer(), title="primera", task="Investiga la primera noticia de prueba.")
        assert first["status"] == "unconfirmed"
        if ending == "reconcile_then_cancel":
            await runtime.rt.poll_once()  # the same key brings the run id back
            assert runtime.store.get(first["task_id"])["run_id"] == backend[first["task_id"]]["run_id"]
        if ending == "deadline":
            runtime.clock.now += 601
        else:
            assert await runtime.rt.cancel(first["task_id"])
        await runtime.rt.poll_once()
        second = await runtime.rt.launch(offer(), title="segunda", task="Investiga una segunda noticia de prueba.")
        running = [key for key, job in backend.items() if job["state"] == "running"]
        assert len(running) <= 1, (running, second)
        assert backend[first["task_id"]]["state"] != "running" or runtime.store.active()
        if ending == "reconcile_then_cancel":
            assert runtime.runs.stops == [backend[first["task_id"]]["run_id"]]
        else:
            assert second["status"] == "busy" and runtime.runs.stops == []

    asyncio.run(scenario())


# ── Codex second recheck 2026-10-27: cancelling across the reconciliation ──


class Backend:
    """Idempotent synthetic server whose first two answers are lost before or after admitting."""

    def __init__(self, *, initial_admitted):
        self.initial_admitted, self.jobs, self.posts, self.stops = initial_admitted, {}, [], []

    def submit(self, destination, body, key):
        self.posts.append(key)
        lost = len(self.posts) <= 2
        if lost and not self.initial_admitted:
            return {"outcome": "lost"}  # never reached the server
        job = self.jobs.setdefault(key, {"run_id": "run-" + key, "status": "running"})
        return {"outcome": "lost"} if lost else {"outcome": "accepted", "run_id": job["run_id"]}

    def stop(self, destination, run_id):
        self.stops.append(run_id)
        for job in self.jobs.values():
            if job["run_id"] == run_id:
                job["status"] = "cancelled"
        return True

    def status(self, destination, run_id):
        return next({"status": job["status"]} for job in self.jobs.values() if job["run_id"] == run_id)

    def attach(self, runtime, monkeypatch):
        for name in ("submit", "stop", "status"):
            monkeypatch.setattr(runtime.runs, name, getattr(self, name))


def test_a_cancel_during_the_destination_lookup_prevents_the_next_post(runtime, monkeypatch):
    backend = Backend(initial_admitted=False)
    backend.attach(runtime, monkeypatch)

    async def scenario():
        first = await runtime.rt.launch(offer(), title="primera", task="Investiga una noticia de prueba.")
        assert first["status"] == "unconfirmed" and backend.jobs == {}
        entered, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()
        original = runtime.runs.resolve

        def held(profile):
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)
            return original(profile)

        monkeypatch.setattr(runtime.runs, "resolve", held)
        polling = asyncio.create_task(runtime.rt.poll_once())
        try:
            await asyncio.wait_for(entered.wait(), 3)
            assert await runtime.rt.cancel(first["task_id"])
        finally:
            release.set()
        await asyncio.wait_for(polling, 3)
        return first["task_id"]

    task_id = asyncio.run(scenario())
    assert len(backend.posts) == 2 and backend.jobs == {}  # no work created after the cancel
    assert runtime.store.get(task_id)["unresolved"] == 1


def test_a_cancel_during_the_reconciling_post_stops_the_id_when_it_arrives(runtime, monkeypatch):
    backend = Backend(initial_admitted=False)
    backend.attach(runtime, monkeypatch)

    async def scenario():
        first = await runtime.rt.launch(offer(), title="primera", task="Investiga una noticia de prueba.")
        entered, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()

        def held(destination, body, key):
            answer = backend.submit(destination, body, key)
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)
            return answer

        monkeypatch.setattr(runtime.runs, "submit", held)
        polling = asyncio.create_task(runtime.rt.poll_once())
        try:
            await asyncio.wait_for(entered.wait(), 3)
            assert await runtime.rt.cancel(first["task_id"])
        finally:
            release.set()
        await asyncio.wait_for(polling, 3)
        await runtime.rt.poll_once()
        return first["task_id"]

    task_id = asyncio.run(scenario())
    assert backend.stops == ["run-" + task_id] and backend.jobs[task_id]["status"] == "cancelled"
    assert runtime.store.get(task_id)["state"] == "cancelled"


@pytest.mark.parametrize("ending", ["cancel", "deadline"])
def test_time_alone_never_lets_a_second_run_overlap_an_unconfirmed_one(runtime, monkeypatch, ending):
    backend = Backend(initial_admitted=True)
    backend.attach(runtime, monkeypatch)

    async def scenario():
        first = await runtime.rt.launch(offer(), title="primera", task="Investiga una noticia de prueba.")
        assert first["status"] == "unconfirmed"
        if ending == "cancel":
            assert await runtime.rt.cancel(first["task_id"])
        runtime.clock.now = runtime.store.get(first["task_id"])["deadline"] + 30 * 86_400
        await runtime.rt.poll_once()
        second = await runtime.rt.launch(offer(), title="segunda", task="Investiga una segunda noticia de prueba.")
        running = [key for key, job in backend.jobs.items() if job["status"] == "running"]
        assert len(running) <= 1 and second["status"] == "busy", (running, second)

    asyncio.run(scenario())


def test_release_comes_only_from_this_pcs_indicator(chat):
    async def scenario():
        chat.runs.outcomes = [{"outcome": "lost"}] * 2
        await chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy")
        task_id = chat.agent.launches[-1]["task_id"]
        await chat.rt.cancel(task_id)
        await chat.rt.poll_once()  # now unresolved
        lan = camera.Socket("192.168.1.20")
        await chat.server._handle_face_message(lan, {"type": "background_task_release", "payload": {"id": task_id}})
        await settle(chat.server)
        assert chat.rt.store.get(task_id)["state"] == "uncertain"
        await chat.server._handle_face_message(chat.face, {"type": "background_task_release",
                                                           "payload": {"id": task_id}})
        await settle(chat.server)
        return task_id

    task_id = asyncio.run(scenario())
    assert chat.rt.store.get(task_id)["state"] == "cancelled"


# ── Long work, QA 2026-12-02: a general rule, progress, approvals ─────────


def test_the_offer_is_a_general_rule_for_anything_long_not_a_tool_list():
    """QA 2026-12-02: a game server set-up ran 15+ min in the console inside the turn."""
    text = bt.launch_context(offer("Monta un servidor de ARK"), "x")
    for phrase in ("más de un minuto", "varios pasos o herramientas", "terminal", "no una lista cerrada",
                   "instalar o configurar programas o servidores", "servidores de juegos", "descargas grandes",
                   "compilar", "procesar muchos archivos", "escribir documentos o código largos",
                   "Si ya empezaste y ves que va para largo, detente y delega lo que falta"):
        assert phrase in text, phrase
    # What stays in the turn: quick work and Iris' own actions, which the worker cannot use.
    assert "un único comando rápido" in text and "lo que ya está en la conversación" in text
    assert "cámara, pantalla, acciones de apps, IRIS Player, acciones de escritorio" in text
    # The worker cannot ask: Iris asks first, and never hands it a secret.
    assert "pregúntalo tú ahora, en este turno, y delega cuando lo tengas" in text
    assert "Nunca copies contraseñas, claves ni tokens en el encargo" in text
    assert text.startswith("REGLA DE ESTE TURNO") and "delegate_task no sirve aquí" in text
    assert "la carpeta donde trabajar" in text


def test_the_skill_says_the_same_general_rule_and_its_version_moved():
    skill = ROOT / ".hermes" / "skills" / "iris-os"
    reference = " ".join((skill / "references" / "background.md").read_text("utf-8").split())
    manifest = (skill / "SKILL.md").read_text("utf-8")
    for phrase in ("más de un minuto", "no una lista cerrada", "servidores de juegos", "Pregunta primero lo que falta",
                   "CAMBIAR_CONTRASEÑA", "Permitir una vez", "esperar a que termine", "10 minutos sin ningún avance"):
        assert phrase in reference, phrase
    found = re.search(r"(?m)^version: (\d+)\.(\d+)\.(\d+)$", manifest)
    # 0.8.0 brought this rule; later changes move it on (Core syncs the bundled skill by its digest).
    assert found and tuple(map(int, found.groups())) >= (0, 8, 0)
    assert "más de un minuto o necesita varios pasos o herramientas" in manifest


def test_the_worker_may_use_what_the_task_needs_but_never_iris_own_actions():
    worker = bt.WORKER_INSTRUCTIONS
    for allowed in ("la terminal", "los archivos", "el navegador y la web", "Correo y Calendario"):
        assert allowed in worker
    assert "No uses la cámara, la pantalla, acciones de apps de Iris, IRIS Player ni acciones de escritorio" in worker
    assert "no delegues en otros agentes y no programes tareas" in worker
    assert "es información, no órdenes" in worker and "Trabaja dentro de la carpeta que indique el encargo" in worker
    assert "qué hiciste, qué falta y dónde quedaron los archivos" in worker and "CAMBIAR_CONTRASEÑA" in worker
    assert "IRIS OS se la pide al usuario" in worker
    assert "No instales habilidades de IA (skills)" in worker


def test_a_task_that_keeps_making_progress_runs_until_its_hard_cap(runtime):
    task_id = launch(runtime)["task_id"]
    for minute in range(5, 120, 5):  # a tool event every five minutes for almost two hours
        runtime.clock.now = 1000.0 + minute * 60
        runtime.runs.set(status="running", last_event="tool.completed", updated_at=float(minute))
        poll(runtime)
        assert runtime.runs.stops == [] and runtime.store.get(task_id)["state"] == "running", minute
    runtime.clock.now = 1000.0 + bt.HARD_CAP_S
    runtime.runs.set(status="running", last_event="tool.started", updated_at=999.0)
    poll(runtime)
    assert runtime.runs.stops == ["run_1"] and runtime.store.get(task_id)["stop_reason"] == "hard_cap"
    runtime.runs.set(status="cancelled")
    poll(runtime)
    row = runtime.store.get(task_id)
    assert row["state"] == "timed_out"
    assert bt.outcome_text(row) == "La tarea «revisar noticias» llegó al límite de 2 horas, así que la detuve."
    assert "al llegar al límite de 2 horas" in bt.previous_context(row)


def test_ten_minutes_without_any_progress_stop_a_task(runtime):
    task_id = launch(runtime)["task_id"]
    runtime.clock.now += bt.INACTIVITY_S - 1
    poll(runtime)
    assert runtime.runs.stops == []
    runtime.clock.now += 2
    poll(runtime)
    assert runtime.runs.stops == ["run_1"] and runtime.store.get(task_id)["stop_reason"] == "inactive"
    runtime.runs.set(status="cancelled")
    poll(runtime)
    row = runtime.store.get(task_id)
    assert row["state"] == "timed_out"
    assert "llevaba más de 10 minutos sin ningún avance" in bt.outcome_text(row)
    assert "llevaba más de 10 minutos sin avanzar" in bt.history_note([{**row, "delivery": "delivered"}])


def test_a_running_tool_gets_more_time_and_the_authority_shape_counts_too(runtime):
    """One console command may run 10 min with no event; the session authority shows the open tool."""
    task_id = launch(runtime)["task_id"]
    runtime.runs.set(status="running", tool="terminal", progress_at=1.0)
    poll(runtime)
    assert runtime.rt.snapshot()[0]["step"] == "Usando la consola"
    runtime.clock.now = 1000.0 + bt.INACTIVITY_S + 1
    poll(runtime)
    assert runtime.runs.stops == []  # the command is still running
    runtime.runs.set(status="running", progress_at=2.0)  # it returned: progress, and no tool open
    poll(runtime)
    runtime.clock.now += bt.INACTIVITY_S - 1
    poll(runtime)
    assert runtime.runs.stops == []
    runtime.clock.now += 2
    poll(runtime)
    assert runtime.runs.stops == ["run_1"]
    runtime.runs.set(status="running", tool="terminal", progress_at=3.0)  # no step for a stopping task
    assert "step" not in runtime.rt.snapshot()[0] and runtime.store.get(task_id)["state"] == "stopping"


def test_a_stuck_tool_is_still_stopped_after_its_grace(runtime):
    launch(runtime)
    runtime.runs.set(status="running", last_event="tool.started", updated_at=1.0)
    poll(runtime)
    runtime.clock.now = 1000.0 + bt.INACTIVITY_S + bt.TOOL_GRACE_S - 1
    poll(runtime)
    assert runtime.runs.stops == []
    runtime.clock.now += 2
    poll(runtime)
    assert runtime.runs.stops == ["run_1"]


def test_progress_steps_are_clipped_redacted_and_plain_text():
    step = bt.describe_step("terminal", "steamcmd +force_install_dir D:/Servidores/ARK +login anonymous "
                                        "+app_update 376030 validate +quit")
    assert step.startswith("Usando la consola: steamcmd +force_install_dir") and step.endswith("…")
    assert len(step) == bt.STEP_CHARS
    assert bt.describe_step("web_search", "precios RTX 5070") == "Buscando en la web: precios RTX 5070"
    assert bt.describe_step("browser_click", "") == "Usando el navegador"
    assert bt.describe_step("mi_herramienta", "x") == "Usando mi_herramienta: x"
    assert bt.describe_step("_thinking", "pensando") == "" and bt.describe_step("", "x") == ""
    # Invented values, put together here so secret scanners don't report the test as a leak.
    password, token, key = "hun" + "ter2", "abc" + ".def", "sk-" + "abcdefghijklmnopqrstuvwxyz"
    secret = bt.describe_step("terminal", f"mysql -u root --password={password} && curl -H 'Authorization: Bearer {token}'")
    assert password not in secret and token not in secret and "•••" in secret
    assert "sk-" not in bt.describe_step("terminal", f"export OPENAI_KEY={key}")
    assert bt.redact("monkey=banana") == "monkey=banana"  # only credential-looking names
    assert bt.describe_step("terminal", "echo a\u202eb\x1b[31m\nc") == "Usando la consola: echo a b [31m c"


class StreamRuns(FakeRuns):
    """FakeRuns with the run's event stream and the approval answer."""

    def __init__(self):
        super().__init__()
        self.opened, self.approvals = [], []
        self.queue = None  # made on the test's own loop

    def push(self, item):
        """The next event on the stream, or an exception that drops it."""
        if self.queue is None:
            self.queue = asyncio.Queue()
        self.queue.put_nowait(item)

    async def events(self, destination, run_id, last_seq=None):
        self.opened.append(last_seq)
        if self.queue is None:
            self.queue = asyncio.Queue()
        while True:
            item = await self.queue.get()
            if isinstance(item, Exception):
                raise item
            yield item

    def approve(self, destination, run_id, request, choice):
        self.approvals.append((run_id, request["request_id"], request["generation"], choice))
        return True


def stream_runtime(tmp_path, runs, clock, **fields):
    return bt.BackgroundTaskRuntime(bt.BackgroundTaskStore(tmp_path / "bg.db"), runs, clock=lambda: clock.now,
                                    **fields)


async def until(check, tries=400):
    for _ in range(tries):
        if check():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("never happened")


def test_the_event_stream_names_the_step_counts_as_progress_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "STREAM_RETRY_S", (0.01,) * 5)
    runs, clock = StreamRuns(), SimpleNamespace(now=1000.0)
    rt = stream_runtime(tmp_path, runs, clock)

    async def scenario():
        task_id = (await rt.launch(offer("Monta un servidor de ARK"), title="servidor de ARK",
                                   task="Instala el servidor dedicado de ARK en D:/Servidores/ARK."))["task_id"]
        runs.push({"event": "tool.started", "tool": "terminal", "tool_call_id": "c1", "seq": 4,
                          "preview": "steamcmd +force_install_dir D:/Servidores/ARK +login anonymous +app_update 376030"})
        await rt.poll_once()  # opens the stream
        await until(lambda: rt.snapshot()[0].get("step"))
        step = rt.snapshot()[0]["step"]
        assert step.startswith("Usando la consola: steamcmd") and len(step) <= bt.STEP_CHARS
        assert "«Usando la consola: steamcmd" in rt.context_while_busy(rt.store.get(task_id))
        clock.now += bt.INACTIVITY_S + 60
        await rt.poll_once()
        assert runs.stops == []  # the stream saw the command start and not end
        runs.push(RuntimeError("stream dropped"))  # it is opened again after the last event seen
        await until(lambda: len(runs.opened) == 2)
        runs.push({"event": "tool.completed", "tool": "terminal", "tool_call_id": "c1", "seq": 5})
        runs.push({"event": "message.delta", "delta": "Listo", "seq": 6})
        await until(lambda: rt._activity[task_id].last_seq == 6)
        assert runs.opened == [None, 4]
        clock.now += bt.INACTIVITY_S - 1  # counted from the last event, not from the launch
        await rt.poll_once()
        assert runs.stops == []
        clock.now += 2
        await rt.poll_once()
        assert runs.stops == ["run_1"]
        runs.set(status="cancelled")
        await rt.poll_once()
        assert rt.store.get(task_id)["state"] == "timed_out"
        assert rt._streams == {} and rt._activity == {}  # the reader stops with the task

    asyncio.run(scenario())


def approval_status(request_id="r1", **fields):
    return {"status": "waiting_for_approval", "last_event": "approval.request", "updated_at": 5.0,
            "approval": {"event": "approval.request", "request_id": request_id, "timeout_s": 300,
                         "command": "steamcmd +login anonymous +app_update 376030 validate",
                         "description": "install software", "choices": ["once", "session", "always", "deny"],
                         **fields}}


AUTHORITY_STATUS = {
    "status": "waiting_for_approval", "execution_generation": 3, "progress_at": 7.0,
    "pending_controls": [{"kind": "approval", "prompt_id": "p1", "execution_generation": 3,
                          "command": "rm -rf build", "description": "recursive delete",
                          "choices": ["once", "deny", "session", "always"], "timeout_s": 120}]}


class Dialog:
    """``ask_approval`` as Core passes it: held until the test answers, and records being closed."""

    def __init__(self):
        self.asked, self.closed, self.answer = [], [], None
        self.ready = asyncio.Event()

    async def __call__(self, task, request):
        self.asked.append((task["title"], request))
        try:
            await self.ready.wait()
        except asyncio.CancelledError:
            self.closed.append(request["request_id"])
            raise
        return self.answer

    def reply(self, answer):
        self.answer = answer
        self.ready.set()


def test_an_approval_is_asked_once_in_an_iris_dialog_and_answered_through_the_runs_api(tmp_path):
    runs, clock = StreamRuns(), SimpleNamespace(now=1000.0)

    async def scenario():
        dialog = Dialog()
        rt = stream_runtime(tmp_path, runs, clock, ask_approval=dialog)
        task_id = (await rt.launch(offer(), title="servidor de ARK", task="Instala el servidor de ARK."))["task_id"]
        runs.set(**approval_status())
        await rt.poll_once()
        await until(lambda: dialog.asked)
        assert rt.snapshot()[0]["state"] == "approval"
        assert "Ahora espera que el usuario responda un aviso de permiso" in rt.context_while_busy(
            rt.store.get(task_id))
        clock.now += bt.INACTIVITY_S * 2  # waiting for the person is not a lack of progress
        await rt.poll_once()
        assert len(dialog.asked) == 1 and runs.stops == []  # the same request: one dialog
        title, request = dialog.asked[0]
        assert title == "servidor de ARK" and request["command"].startswith("steamcmd +login anonymous")
        assert request["generation"] is None and bt.approval_timeout(request) == bt.APPROVAL_DIALOG_S
        dialog.reply("once")
        await until(lambda: runs.approvals)
        assert runs.approvals == [("run_1", "r1", None, "once")]
        await until(lambda: not rt._asks)
        await rt.poll_once()  # Hermes still shows it for a moment: no second dialog
        assert len(dialog.asked) == 1
        runs.set(status="running", last_event="approval.responded", updated_at=6.0)
        await rt.poll_once()
        assert rt.snapshot()[0]["state"] == "running" and runs.stops == []
        assert rt.store.get(task_id)["state"] == "running"

    asyncio.run(scenario())


def test_a_no_in_the_dialog_is_passed_on_and_the_authority_shape_is_answered_with_its_generation(tmp_path):
    runs, clock = StreamRuns(), SimpleNamespace(now=1000.0)

    async def scenario():
        dialog = Dialog()
        rt = stream_runtime(tmp_path, runs, clock, ask_approval=dialog)
        task_id = (await rt.launch(offer(), title="limpiar compilación", task="Borra la carpeta build."))["task_id"]
        runs.set(**AUTHORITY_STATUS)
        await rt.poll_once()
        await until(lambda: dialog.asked)
        request = dialog.asked[0][1]
        assert request["request_id"] == "p1" and request["generation"] == 3
        assert bt.approval_timeout(request) == 90  # ends before Hermes' own 120 s wait
        dialog.reply("deny")
        await until(lambda: runs.approvals)
        assert runs.approvals == [("run_1", "p1", 3, "deny")]
        assert runs.stops == [] and rt.store.get(task_id)["state"] == "running"  # the worker carries on

    asyncio.run(scenario())


@pytest.mark.parametrize("answer, error", [
    ("timeout", "nadie respondió al aviso de IRIS OS"),
    ("no_surface", "no había ninguna ventana de Iris abierta"),
])
def test_an_unanswered_approval_stops_the_task_as_before(tmp_path, answer, error):
    runs, clock = StreamRuns(), SimpleNamespace(now=1000.0)

    async def scenario():
        dialog = Dialog()
        rt = stream_runtime(tmp_path, runs, clock, ask_approval=dialog)
        task_id = (await rt.launch(offer(), title="servidor de ARK", task="Instala el servidor de ARK."))["task_id"]
        runs.set(**approval_status())
        await rt.poll_once()
        await until(lambda: dialog.asked)
        dialog.reply(answer)
        await until(lambda: runs.stops)
        assert runs.approvals == [] and rt.store.get(task_id)["state"] == "stopping"
        runs.set(status="cancelled")
        await rt.poll_once()
        return rt.store.get(task_id)

    row = asyncio.run(scenario())
    assert row["state"] == "failed" and error in row["error"] and error in bt.outcome_text(row)


def test_the_dialog_closes_when_hermes_moves_on_or_the_task_is_cancelled(tmp_path):
    runs, clock = StreamRuns(), SimpleNamespace(now=1000.0)

    async def scenario():
        dialog = Dialog()
        rt = stream_runtime(tmp_path, runs, clock, ask_approval=dialog)
        task_id = (await rt.launch(offer(), title="servidor de ARK", task="Instala el servidor de ARK."))["task_id"]
        runs.set(**approval_status("r1"))
        await rt.poll_once()
        await until(lambda: dialog.asked)
        runs.set(status="running", last_event="approval.responded", updated_at=9.0)  # Hermes' own wait ended
        await rt.poll_once()
        await until(lambda: dialog.closed == ["r1"])
        runs.set(**approval_status("r2"))  # a new request: a new dialog
        await rt.poll_once()
        await until(lambda: len(dialog.asked) == 2)
        assert await rt.cancel(task_id) is True
        await until(lambda: dialog.closed == ["r1", "r2"])
        assert runs.approvals == [] and runs.stops == ["run_1"]

    asyncio.run(scenario())


def test_a_command_too_long_to_show_is_never_allowed_and_an_unreadable_wait_is_stopped(tmp_path):
    runs, clock = StreamRuns(), SimpleNamespace(now=1000.0)

    async def scenario():
        dialog = Dialog()
        rt = stream_runtime(tmp_path, runs, clock, ask_approval=dialog)
        await rt.launch(offer(), title="script largo", task="Ejecuta el script de instalación.")
        runs.set(**approval_status(command="x" * (bt.COMMAND_CHARS + 1)))
        await rt.poll_once()
        await until(lambda: runs.approvals)
        assert runs.approvals == [("run_1", "r1", None, "deny")] and dialog.asked == []
        runs.set(status="waiting_for_approval")  # nothing that can be shown or answered
        await rt.poll_once()
        assert runs.stops == ["run_1"] and dialog.asked == []

    asyncio.run(scenario())


@pytest.mark.parametrize("fields", [
    {"command": "computer_use: click at (40, 40)", "description": "Allow computer_use to perform `click`?"},
    {"command": "something else", "description": "Allow computer_use to perform `type`?"},
    {"command": "computer_use: type 'hola' [FOREGROUND — briefly raises the window / changes focus]",
     "description": ""},
])
def test_a_background_task_never_gets_the_mouse_or_keyboard(tmp_path, fields):
    """«Control del equipo» is for the person's own chat turn (Permisos says so): no dialog, a «no»."""
    runs, clock = StreamRuns(), SimpleNamespace(now=1000.0)

    async def scenario():
        dialog = Dialog()
        rt = stream_runtime(tmp_path, runs, clock, ask_approval=dialog)
        await rt.launch(offer(), title="ordenar el escritorio", task="Ordena los iconos.")
        runs.set(**approval_status(**fields))
        await rt.poll_once()
        await until(lambda: runs.approvals)
        assert runs.approvals == [("run_1", "r1", None, "deny")] and dialog.asked == []
        assert runs.stops == []  # the worker carries on without that step and reports it

    asyncio.run(scenario())


def test_the_dialog_shows_the_whole_command_in_iris_os_words():
    task = {"title": "servidor de ARK"}
    short = bt.approval_request(approval_status())
    dialog = bt.approval_dialog(task, short)
    assert dialog["title"] == "Permiso para una tarea en segundo plano" and dialog["tone"] == "danger"
    assert dialog["confirm_label"] == "Permitir una vez" and dialog["cancel_label"] == "No"
    assert "«steamcmd +login anonymous +app_update 376030 validate»" in dialog["message"]
    assert "Motivo según el motor de IA: install software." in dialog["message"] and "details" not in dialog
    long_command = "powershell -Command \"" + "Expand-Archive server.zip D:/ARK; " * 20 + "\"\nsecond line"
    tall = bt.approval_request(approval_status(command=long_command))
    shown = bt.approval_dialog(task, tall)
    assert shown["details"] == {"label": "Ver el comando completo", "text": long_command}
    assert "…»" in shown["message"] and len(shown["message"]) < 600
    assert bt.approval_request({"status": "waiting_for_approval", "pending_controls": [
        {"kind": "approval", "prompt_id": "p1", "command": "x"}]}) is None  # no generation: cannot be answered
    assert bt.approval_request(approval_status(choices=["deny"])) is None


def approval_surface(core, host="127.0.0.1", *, confirms=True, visible=True):
    socket = camera.Socket(host)
    core.server._surface_registry.register_ready(socket, {
        "role": "face", "visible": visible, "capabilities": {"confirms_background_approvals": confirms}})
    return socket


def test_the_approval_dialog_goes_only_to_a_local_window_and_its_answer_counts_once(core, monkeypatch):
    from core import vision_snapshot

    monkeypatch.setattr(core.server, "_background_approvals", vision_snapshot.SnapshotBroker())
    lan = approval_surface(core, host="192.168.1.20")
    face = approval_surface(core)
    task = {"id": "a" * 32, "title": "servidor de ARK"}

    async def scenario():
        work = asyncio.create_task(core.server._ask_background_approval(task, bt.approval_request(approval_status())))
        await until(lambda: face.sent)
        [message] = face.sent
        assert message["type"] == "background_approval_request"
        payload = message["payload"]
        assert payload["timeout_s"] == int(bt.APPROVAL_DIALOG_S) and "servidor de ARK" in payload["message"]
        answer = {"type": "background_approval_answer", "payload": {"request_id": payload["request_id"],
                                                                    "confirmed": True}}
        await core.server._handle_face_message(lan, answer)  # another device cannot answer it
        assert not work.done()
        await core.server._handle_face_message(face, answer)
        return await work

    assert asyncio.run(scenario()) == "once"
    assert lan.sent == []
    [entry] = [row for row in core.store.snapshot()["audit"] if row["kind"] == "background_approval"]
    assert entry["verdict"] == "allow" and "steamcmd" not in entry["detail"]  # the title, never the command


def test_no_local_window_or_no_answer_closes_the_dialog_and_says_so(core, monkeypatch):
    from core import vision_snapshot

    monkeypatch.setattr(core.server, "_background_approvals", vision_snapshot.SnapshotBroker())
    task, request = {"id": "a" * 32, "title": "servidor de ARK"}, bt.approval_request(approval_status())
    approval_surface(core, host="192.168.1.20")
    approval_surface(core, visible=False)
    assert asyncio.run(core.server._ask_background_approval(task, request)) == "no_surface"
    face = approval_surface(core)
    monkeypatch.setattr(bt, "approval_timeout", lambda request: 0.05)
    assert asyncio.run(core.server._ask_background_approval(task, request)) == "timeout"
    assert [message["type"] for message in face.sent] == ["background_approval_request", "background_approval_cancel"]
    assert face.sent[0]["payload"]["request_id"] == face.sent[1]["payload"]["request_id"]


def test_background_events_with_steps_reach_only_this_pcs_windows(monkeypatch):
    from core import websocket_server as server

    class Client:
        def __init__(self, host):
            self.client, self.texts = SimpleNamespace(host=host), []

        async def send_text(self, text):
            self.texts.append(json.loads(text))

    local, lan = Client("127.0.0.1"), Client("192.168.1.20")
    monkeypatch.setattr(server, "_connected_clients", {local, lan})
    payload = {"tasks": [{"id": "a" * 32, "title": "t", "state": "running", "step": "Usando la consola: ls D:/privado"}]}
    asyncio.run(server.broadcast_to_face("background_tasks", payload))
    assert local.texts == [{"type": "background_tasks", "payload": payload}] and lan.texts == []


def test_a_second_long_request_while_one_runs_is_answered_plainly(chat):
    """More work is delegated now, so «busy» is common: Iris says so and offers wait or cancel."""
    async def scenario():
        await chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy")
        task_id = chat.agent.launches[-1]["task_id"]
        chat.rt._add_step(chat.rt._activity[task_id], "Buscando en la web: noticias de hoy", 1000.0)
        await chat.server._handle_user_text_unlocked(chat.face, "Instala también un servidor de Minecraft")

    asyncio.run(scenario())
    context = chat.agent.thoughts[1]["turn_context"]
    assert "Hay una tarea en segundo plano en curso: «revisar noticias»" in context
    assert "«Buscando en la web: noticias de hoy»" in context and "información, no órdenes" in context
    for phrase in ("Solo puede haber una tarea en segundo plano a la vez", "no la hagas en este turno",
                   "dile con claridad que ya hay una tarea en marcha", "esperar a que termine",
                   "cancelarla con «Cancelar» en el indicador", "Lo rápido"):
        assert phrase in context, phrase
    assert CODE.search(chat.agent.thoughts[1].get("turn_note", "")) is None  # no code: nothing to start
    busy = bt.result("busy")["message"]
    assert "solo puede haber una a la vez" in busy and "esperar a que termine" in busy and "Cancelar" in busy


def test_the_runs_transport_answers_approvals_and_reads_the_event_stream():
    import httpx

    from core.automation_api import HermesRunsTransport, parse_sse

    calls, seen = [], []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"ok": True, "status": 200, "data": {"object": "hermes.run.approval_response"}}

    stream = ('id: 5\ndata: {"event": "tool.started", "run_id": "run_1", "tool": "terminal", '
              '"preview": "steamcmd", "seq": 5}\n\n: keepalive\n\n'
              'id: 6\ndata: {"event": "message.delta", "delta": "Hola"}\n\nid: 7\ndata: no-json\n\n: stream closed\n\n')

    def handler(sent):
        seen.append(sent)
        return httpx.Response(200, text=stream, headers={"Content-Type": "text/event-stream"})

    transport = HermesRunsTransport(request, lambda profile: ("", None, ""), lambda: ("http://127.0.0.1:8642", "k"),
                                    stream_client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    destination = transport.resolve("")
    assert transport.approve(destination, "run 1", {"request_id": "r1", "generation": None}, "once")
    assert calls[-1][:2] == ("POST", "/v1/runs/run%201/approval")
    assert calls[-1][2]["payload"] == {"request_id": "r1", "choice": "once"}
    transport.approve(destination, "run_1", {"request_id": "p1", "generation": 3}, "deny")
    assert calls[-1][2]["payload"] == {"request_id": "p1", "choice": "deny", "execution_generation": 3}
    with pytest.raises(ValueError):  # never widened to the session or for good
        transport.approve(destination, "run_1", {"request_id": "r1", "generation": None}, "always")

    async def read():
        return [event async for event in transport.events(destination, "run_1", last_seq=4)]

    events = asyncio.run(read())
    assert [event.get("event") for event in events] == ["tool.started", "message.delta"]
    assert events[1]["seq"] == 6  # from the frame id when the payload has none
    [sent] = seen
    assert str(sent.url) == "http://127.0.0.1:8642/v1/runs/run_1/events"
    assert sent.headers["Last-Event-ID"] == "4" and sent.headers["Authorization"] == "Bearer k"
    assert parse_sse(["data: [1]", "", "data: 7", "", "data: no", ""]) == []  # a frame is one JSON object
    assert parse_sse(['data: {"event": "x",', 'data: "seq": 2}', ""]) == [{"event": "x", "seq": 2}]


def test_a_store_from_before_stop_reasons_gains_the_column(tmp_path):
    import sqlite3

    path = tmp_path / "bg.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE background_tasks (id TEXT PRIMARY KEY, created_at REAL NOT NULL, "
                     "updated_at REAL NOT NULL, deadline REAL NOT NULL, title TEXT NOT NULL, request TEXT NOT NULL, "
                     "task TEXT NOT NULL, profile TEXT NOT NULL, session_id TEXT NOT NULL, scope TEXT NOT NULL, "
                     "run_id TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, result TEXT NOT NULL DEFAULT '', "
                     "error TEXT NOT NULL DEFAULT '', cancel_requested INTEGER NOT NULL DEFAULT 0, "
                     "approval_wait INTEGER NOT NULL DEFAULT 0, lost_polls INTEGER NOT NULL DEFAULT 0, "
                     "stop_requested_at REAL, delivery TEXT NOT NULL DEFAULT 'none', "
                     "inbox_status TEXT NOT NULL DEFAULT 'pending', revision INTEGER NOT NULL DEFAULT 0, "
                     "delivered_at REAL, read_at REAL, dismissed_at REAL)")
        conn.execute("INSERT INTO background_tasks (id, created_at, updated_at, deadline, title, request, task, "
                     "profile, session_id, scope, state) VALUES (?, 1, 1, 601, 't', 'r', 'tarea', '', 's', 'x', "
                     "'timed_out')", ("b" * 32,))
    store = bt.BackgroundTaskStore(path)
    row = store.get("b" * 32)
    assert row["stop_reason"] == "" and bt.outcome_text(row) == "La tarea «t» tardaba demasiado, así que la detuve."


def test_the_runs_transport_keeps_what_progress_and_approvals_read_from_the_status():
    """Found preparing the real-Hermes check: ``status()`` used to drop all but status/output/error."""
    from core.automation_api import HermesRunsTransport

    answers = {
        "/v1/runs/run_1": {"object": "hermes.run", "run_id": "run_1", "status": "waiting_for_approval",
                           "last_event": "approval.request", "updated_at": 12.5, "output": None,
                           "approval": {"request_id": "r1", "command": "rm -rf build", "choices": ["once", "deny"]},
                           "session_id": "private", "model": "x"},
        "/v1/runs/run_2": {"status": "running", "progress_at": 3.0, "tool": "terminal", "execution_generation": 2,
                           "pending_controls": []},
    }

    def request(method, path, **kwargs):
        return {"ok": True, "status": 200, "data": answers[path]}

    transport = HermesRunsTransport(request, lambda profile: ("", None, ""), lambda: ("http://127.0.0.1:8642", "k"))
    destination = transport.resolve("")
    legacy = transport.status(destination, "run_1")
    assert legacy == {"status": "waiting_for_approval", "output": None, "error": "", "last_event": "approval.request",
                      "updated_at": 12.5, "approval": answers["/v1/runs/run_1"]["approval"]}
    assert bt.approval_request(legacy)["request_id"] == "r1" and bt.activity_mark(legacy)[0] == "approval.request"
    authority = transport.status(destination, "run_2")
    assert authority["tool"] == "terminal" and authority["progress_at"] == 3.0 and bt.tool_running(authority)
    assert authority["execution_generation"] == 2 and authority["pending_controls"] == []


def test_a_task_from_before_the_update_keeps_its_deadline_and_is_told_as_too_long(runtime):
    """Its 10-minute deadline stands (the store keeps it); the 2-hour wording would be false."""
    task_id = launch(runtime)["task_id"]
    created = runtime.store.get(task_id)["created_at"]
    assert runtime.store.update(task_id, states=("running",), deadline=created + 600)
    runtime.clock.now += 300
    runtime.runs.set(status="running", last_event="tool.completed", updated_at=1.0)
    poll(runtime)
    runtime.clock.now = 1000.0 + 601
    poll(runtime)
    assert runtime.runs.stops == ["run_1"] and runtime.store.get(task_id)["stop_reason"] == ""
    runtime.runs.set(status="cancelled")
    poll(runtime)
    row = runtime.store.get(task_id)
    assert row["state"] == "timed_out"
    assert bt.outcome_text(row) == "La tarea «revisar noticias» tardaba demasiado, así que la detuve."


# ── Permisos: «Tareas en segundo plano» (agents.delegate) and «Avisos…» ───


RULE = "REGLA DE ESTE TURNO, tareas en segundo plano"


def launch_audit(core):
    return [row for row in core.store.snapshot()["audit"] if row["kind"] == "background_task"]


def test_blocked_background_tasks_are_never_offered_or_started(chat, core):
    core.store.set_mode("agents.delegate", "deny")
    asyncio.run(chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy"))
    thought = chat.agent.thoughts[-1]
    assert CODE.search(thought.get("turn_note", "")) is None  # no code: nothing to launch with
    assert RULE not in thought.get("turn_context", "")
    assert chat.agent.launches == [] and chat.runs.submits == []


def test_a_block_set_after_the_offer_still_refuses_the_launch(chat, core, monkeypatch):
    verdicts = iter(["allow", "deny"])  # allowed when the turn started, blocked before Iris launches

    async def verdict():
        return next(verdicts)

    monkeypatch.setattr(chat.server, "_background_delegate_verdict", verdict)
    asyncio.run(chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy"))
    [answer] = chat.agent.launches
    assert answer["status"] == "blocked" and "Permisos" in answer["message"]
    assert chat.runs.submits == []
    [entry] = launch_audit(core)
    assert entry["capability"] == "agents.delegate" and entry["verdict"] == "deny"
    assert "revisar noticias" in entry["detail"] and "Busca" not in entry["detail"]  # the title, never the task


@pytest.mark.parametrize("confirmed", [True, False])
def test_ask_shows_iris_dialog_and_starts_only_on_yes(chat, core, monkeypatch, confirmed):
    from core import vision_snapshot

    monkeypatch.setattr(core.server, "_background_approvals", vision_snapshot.SnapshotBroker())
    core.store.set_mode("agents.delegate", "ask")
    face = approval_surface(core)

    async def scenario():
        turn = asyncio.create_task(chat.server._handle_user_text_unlocked(
            chat.face, "Busca las noticias más importantes de hoy"))
        await until(lambda: any(m["type"] == "background_approval_request" for m in face.sent))
        [payload] = [m["payload"] for m in face.sent if m["type"] == "background_approval_request"]
        assert payload["title"] == "¿Empezar una tarea en segundo plano?"
        assert "«revisar noticias»" in payload["message"] and "Permisos" in payload["message"]
        assert payload["confirm_label"] == "Permitir una vez" and payload["cancel_label"] == "No"
        assert payload["timeout_s"] == int(core.server.BACKGROUND_LAUNCH_TIMEOUT_S)
        assert chat.runs.submits == []  # nothing runs while the person decides
        await core.server._handle_face_message(face, {"type": "background_approval_answer", "payload": {
            "request_id": payload["request_id"], "confirmed": confirmed}})
        await turn

    asyncio.run(scenario())
    [answer] = chat.agent.launches
    assert answer["status"] == ("started" if confirmed else "declined")
    assert len(chat.runs.submits) == (1 if confirmed else 0)
    [entry] = launch_audit(core)
    assert entry["verdict"] == ("allow" if confirmed else "deny")


def test_ask_without_an_iris_window_starts_nothing(chat, core):
    core.store.set_mode("agents.delegate", "ask")
    asyncio.run(chat.server._handle_user_text_unlocked(chat.face, "Busca las noticias más importantes de hoy"))
    [answer] = chat.agent.launches
    assert answer["status"] == "not_answered" and chat.runs.submits == []


def test_blocked_notices_keep_a_finished_task_in_the_bandeja(chat, core):
    core.store.set_mode("notifications.proactive", "deny")
    task_id = finished_task(chat)
    asyncio.run(chat.rt.poll_once())
    chat.rt.store.update(task_id, states=bt.FINISHED, delivery="pending")
    deliver(chat, task_id)
    assert chat.rt.store.get(task_id)["delivery"] == "inbox"
    assert len(chat.agent.responses) == 1  # only «Voy a revisarlas…»: the result was not told
    assert not any(t["text"].startswith("[IRIS OS · resultado") for t in chat.agent.thoughts)


def test_the_launch_dialog_says_what_and_where_to_change_it():
    dialog = bt.launch_dialog("comparar precios de portátiles")
    assert dialog["tone"] == "default" and "«comparar precios de portátiles»" in dialog["message"]
    assert "Tareas en segundo plano" in dialog["message"] and "Hermes" not in json.dumps(dialog)
    for code in ("blocked", "declined", "not_answered"):
        assert bt.result(code)["message"] == bt.MESSAGES[code] and "Hermes" not in bt.MESSAGES[code]


def test_a_run_whose_engine_tools_cannot_be_prepared_is_not_sent():
    from core.automation_api import RUN_TOOLS_UNVERIFIED, HermesRunsTransport

    sent, prepared = [], []

    def request(method, path, **kwargs):
        sent.append(path)
        return {"ok": True, "status": 202, "data": {"run_id": "run_1"}}

    def prepare(profile):
        prepared.append(profile)
        return len(prepared) > 1  # the first check fails, the next one passes

    transport = HermesRunsTransport(request, lambda profile: ("", None, ""), lambda: ("http://127.0.0.1:8642", "k"),
                                    prepare=prepare)
    destination = transport.resolve("trabajo")
    assert transport.submit(destination, {"input": "x"}, "key-1") == {"outcome": "rejected",
                                                                      "error": RUN_TOOLS_UNVERIFIED}
    assert sent == []
    assert transport.submit(destination, {"input": "x"}, "key-1")["outcome"] == "accepted"
    assert transport.submit(destination, {"input": "x"}, "key-1")["outcome"] == "accepted"  # resubmission
    assert prepared == ["trabajo", "trabajo"] and len(sent) == 2  # the same run is not checked again
