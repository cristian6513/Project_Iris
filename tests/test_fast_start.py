"""The room opens while the AI engine is still starting, and nobody waits twice (audit 2026-12-23, N05, N12).

IRIS waited for the engine to answer (some 16 s), then for Core and then for the room: 32–34 s of
loading screen. Now they start together, a message written meanwhile waits and is answered by itself,
and an engine that ended with the PC is started without calling it a crash.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi.responses import JSONResponse

from core import desktop, engine_supervisor as es, local_ports
from core import hermes_bridge as bridge_module
from core.process_launcher import ProcessHandle
from tests.test_conversation_days import Preferences, SessionsHermes, agent_for
from tests.test_desktop import profile  # noqa: F401
from tests.test_engine_supervisor import RECORD, scene  # noqa: F401
from tests.test_f03b_vision_snapshot import core  # noqa: F401
from tests.test_hermes_session_transport import make_bridge
from tests.test_open_turns import finish, press_stop, run, world  # noqa: F401

FACE = "http://127.0.0.1:9876/face/"


# ── Closed ports ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_closed_port_is_known_at_once_and_an_open_one_is_never_called_closed():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        begin = time.monotonic()
        assert await local_ports.port_closed("127.0.0.1", port) is (os.name == "nt")
        assert time.monotonic() - begin < 1.5  # Windows needs 2 s to give up
        server.listen()
        assert not local_ports.nobody_listens(port)
        assert await local_ports.port_closed("127.0.0.1", port) is False


@pytest.mark.asyncio
async def test_a_program_that_is_not_in_the_table_is_still_found(monkeypatch):
    # WSL with its network shared answers on this PC without a Windows listener.
    monkeypatch.setattr(local_ports, "nobody_listens", lambda _port: True)
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        assert await local_ports.port_closed("127.0.0.1", server.getsockname()[1]) is False


@pytest.mark.asyncio
async def test_another_computer_is_always_asked(monkeypatch):
    monkeypatch.setattr(local_ports, "nobody_listens", Mock(side_effect=AssertionError("only for this PC")))
    assert await local_ports.port_closed("192.168.1.50", 8642) is False


# ── The desktop opens the room before the engine answers ───────

@pytest.fixture
def start(profile, monkeypatch):  # noqa: F811
    """A desktop whose engine has a process at once and answers when the test says."""
    (profile[0] / "config.json").write_text("{}")
    state = SimpleNamespace(process=False, answer=asyncio.Event(), result={"status": "success"}, launched=[],
                            confirmed=Mock(return_value=True), core_up=True)

    async def start_gateway():
        state.process = True
        await state.answer.wait()
        return JSONResponse(state.result)

    async def probe(_config):
        return FACE if state.launched and state.core_up else None

    def launch(**kwargs):
        state.launched.append(kwargs)
        return ProcessHandle(123, 9876, "isolated.log", 1.0)

    monkeypatch.setattr("wizard.app.start_gateway", start_gateway)
    monkeypatch.setattr(desktop, "engine_running", lambda: state.process)
    monkeypatch.setattr(desktop, "probe_iris", probe)
    monkeypatch.setattr(desktop, "launch_iris", launch)
    monkeypatch.setattr(desktop, "confirm_installation", state.confirmed)
    state.runtime = desktop.DesktopRuntime(ready_timeout=5)
    return state


async def settled(check, timeout=5):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_the_room_opens_while_the_engine_is_still_starting(start):
    await asyncio.wait_for(start.runtime._start(), 5)
    assert start.runtime.state["phase"] == "ready" and start.runtime.state["face_url"] == FACE
    assert len(start.launched) == 1 and not start.runtime.engine.done()
    # A new version is proven by its engine too: until then an update can still go back.
    start.confirmed.assert_not_called()
    start.answer.set()
    await settled(lambda: start.confirmed.called)
    await start.runtime.close()


@pytest.mark.asyncio
async def test_a_version_whose_engine_does_not_start_is_not_confirmed(start):
    await asyncio.wait_for(start.runtime._start(), 5)
    start.result = {"status": "warning", "code": "gateway_not_listening", "message": "No responde."}
    start.answer.set()
    await settled(lambda: start.runtime._confirming.done())
    start.confirmed.assert_not_called()
    assert start.runtime.state["phase"] == "ready"  # in the room, Iris says what happens


@pytest.mark.asyncio
async def test_an_engine_that_crashes_before_the_room_is_ready_is_told_on_the_welcome_screen(start):
    start.core_up = False
    start.result = {"status": "error", "code": "gateway_crashed", "message": "Se cerró.", "log_path": "motor.log"}
    task = asyncio.create_task(start.runtime._start())
    await settled(lambda: start.launched)
    start.answer.set()
    await asyncio.wait_for(task, 5)
    assert start.runtime.state["phase"] == "error" and start.runtime.state["message"] == "Se cerró."
    assert start.runtime.state["log_path"] == "motor.log"


@pytest.mark.asyncio
async def test_what_stops_a_start_for_good_still_opens_no_room(start, monkeypatch):
    monkeypatch.setattr("wizard.app.start_gateway", AsyncMock(return_value=JSONResponse(
        {"status": "error", "code": "missing_api_key", "message": "Falta tu clave."})))
    await start.runtime._start()
    assert start.runtime.state["phase"] == "setup" and start.runtime.state["section"] == "ai"
    assert start.launched == []


@pytest.mark.asyncio
async def test_an_engine_another_window_is_starting_is_enough_for_the_room(start, monkeypatch):
    start.process = True
    monkeypatch.setattr("wizard.app.start_gateway", AsyncMock(return_value=JSONResponse(
        {"status": "pending", "code": "gateway_runtime_pending", "message": "Ya se está iniciando."}, status_code=202)))
    await asyncio.wait_for(start.runtime._start(), 5)
    assert start.runtime.state["phase"] == "ready"


@pytest.mark.asyncio
async def test_a_second_try_shares_the_engine_that_is_starting_and_closing_ends_everything(start, monkeypatch):
    await asyncio.wait_for(start.runtime._start(), 5)
    engine = start.runtime.engine
    await asyncio.wait_for(start.runtime._start(), 5)
    assert start.runtime.engine is engine
    await start.runtime.close()
    assert engine.cancelled()


# ── An engine that ended with the PC did not crash (N12) ───────

@pytest.mark.asyncio
async def test_an_engine_already_gone_when_iris_opened_is_started_and_not_called_a_crash(scene):  # noqa: F811
    scene.supervisor._record = None  # this Core never saw it alive
    await scene.supervisor.step()
    assert scene.launched == [RECORD] and scene.waits == [] and scene.supervisor.attempts == 0
    assert [item["state"] for item in scene.seen] == ["starting", "ready"]
    assert "cerró" not in json.dumps(scene.seen, ensure_ascii=False)
    scene.gone = True  # but if the one it started dies, that is a crash like any other
    await scene.supervisor.step()
    assert scene.supervisor.attempts == 1 and scene.waits == [1]
    assert "se cerró de golpe" in scene.seen[-2]["message"]


@pytest.mark.asyncio
async def test_that_start_is_free_only_once(scene):  # noqa: F811
    scene.supervisor._record = None
    scene.answers = [{"status": "error", "code": "launch_failed"}] * 9
    for _ in range(8):
        await scene.supervisor.step()
    assert scene.waits == [1, 5, 20] and len(scene.launched) == 4 and scene.supervisor.state == "failed"


# ── A message written meanwhile waits ───────────────────────────

@pytest.fixture
def starting(monkeypatch):
    supervisor = es.EngineSupervisor(announce=None)
    supervisor.state, supervisor._looked = "starting", True
    monkeypatch.setattr(es, "supervisor", supervisor)
    return supervisor


@pytest.mark.asyncio
@pytest.mark.parametrize("state,expected", [("ready", True), ("failed", False), ("off", False)])
async def test_waiting_ends_when_the_engine_is_up_or_when_it_needs_the_person(starting, state, expected):
    waiting = asyncio.create_task(es.wait_while_starting())
    await asyncio.sleep(0.15)
    assert not waiting.done()
    starting.state = state
    assert await asyncio.wait_for(waiting, 2) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["ready", "off", "failed", "setup", "unresponsive"])
async def test_nothing_waits_for_an_engine_that_is_not_on_its_way(starting, state):
    starting.state = state
    begin = time.monotonic()
    assert await es.wait_while_starting() is False
    assert time.monotonic() - begin < 0.04


@pytest.mark.asyncio
async def test_a_wait_has_an_end(starting):
    assert await starting.wait_while_starting(limit=0.2) is False


def test_a_message_written_early_is_answered_by_itself(world, starting):  # noqa: F811
    reconnected = []

    async def reconnect():
        reconnected.append(starting.state)
        return True

    world.agent.bridge.reconnect = reconnect

    async def scenario():
        turn = await world.say(world.a, "hola")
        await asyncio.sleep(0.2)
        assert world.agent.thoughts == [] and reconnected == []
        assert world.a.heard("user_message")  # it is in the chat while it waits
        starting.state = "ready"
        await finish(turn)
        assert [thought["text"] for thought in world.agent.thoughts] == ["hola"] and reconnected == ["ready"]
        assert world.questions() == ["hola"]

    run(scenario())


def test_a_message_stopped_while_it_waits_never_reaches_the_ai(world, starting):  # noqa: F811
    async def scenario():
        turn = await world.say(world.a, "borra la carpeta A")
        await asyncio.sleep(0.2)
        await press_stop(world)
        await finish(turn)
        starting.state = "ready"
        await asyncio.sleep(0.1)
        assert world.agent.thoughts == [] and world.questions() == ["borra la carpeta A"]
        assert world.a.heard("turn_ended")[0]["stopped"] is True

    run(scenario())


# ── The conversation, before the engine confirms it ─────────────

SAVED = "IRIS-iris-20261129-dddd4444"


def test_the_chat_shows_the_saved_conversation_before_the_engine_is_up(tmp_path):
    bridge = make_bridge(tmp_path, SessionsHermes("locked_completed.sse"))
    agent = agent_for(bridge, Preferences({"continuity.active_session_id": SAVED}))

    async def go():
        bridge._is_available = False
        assert await agent._restore_conversation() is False
        await bridge._client.aclose()

    asyncio.run(go())
    assert agent._session_id == SAVED and not agent._continuity_active and not agent._conversation_restored


@pytest.mark.parametrize("answer", ["slow", 503])
def test_an_engine_too_busy_to_answer_does_not_lose_the_conversation(tmp_path, answer):
    def respond(_request):
        if answer == "slow":
            raise httpx.ReadTimeout("busy")
        return httpx.Response(answer, json={})

    bridge = make_bridge(tmp_path, respond)
    preferences = Preferences({"continuity.active_session_id": SAVED})
    agent = agent_for(bridge, preferences)

    async def go():
        assert await agent._restore_conversation() is False
        await bridge._client.aclose()

    asyncio.run(go())
    assert preferences.writes == [] and agent._conversation_restored is False  # asked again by the next turn


def test_a_conversation_the_engine_no_longer_has_is_left(tmp_path):
    bridge = make_bridge(tmp_path, SessionsHermes("locked_completed.sse"))
    preferences = Preferences({"continuity.active_session_id": SAVED})
    agent = agent_for(bridge, preferences)

    async def go():
        bridge._is_available = False
        await agent._restore_conversation()
        bridge._is_available = True
        assert await agent._restore_conversation() is False
        await bridge._client.aclose()

    asyncio.run(go())
    assert preferences.saved["continuity.active_session_id"] == "" and agent._session_id == "default"
    assert agent._conversation_restored is True


def test_the_message_and_the_preparation_restore_it_once_between_them(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge_module, "keep_unusable_tools_off", lambda _profile=None: True)
    hermes = SessionsHermes("locked_completed.sse")
    hermes.rows[SAVED] = {"message_count": 4, "last_active": time.time()}
    bridge = make_bridge(tmp_path, hermes)
    agent = agent_for(bridge, Preferences({"continuity.active_session_id": SAVED}))
    order = []

    async def go():
        agent._restore_lock = asyncio.Lock()
        restore = bridge.restore_session

        async def slow(session_id):
            order.append("busca")
            await asyncio.sleep(0.05)
            return await restore(session_id)

        bridge.restore_session = slow
        await asyncio.gather(agent._restore_once(), agent._think("hola"))
        await bridge._client.aclose()

    asyncio.run(go())
    assert order == ["busca"]
    assert [path for _m, path, _b in hermes.requests if path.endswith("/chat/stream")] == [
        f"/api/sessions/{SAVED}/chat/stream"]


# ── Ready for the first message ─────────────────────────────────

def test_the_model_list_waits_for_the_message_that_was_waiting(monkeypatch):
    from core import agent as agent_module

    events = []

    async def broadcast(kind, _payload):
        events.append(kind)

    monkeypatch.setattr(agent_module, "broadcast_to_face", broadcast)
    agent = agent_module.IRISAgent.__new__(agent_module.IRISAgent)
    agent._conversation_restored, agent._engine_preparation = True, None
    agent.bridge = SimpleNamespace(is_available=False, reconnect=AsyncMock(return_value=True), session_id="s",
                                   warm_up=AsyncMock(side_effect=lambda: events.append("preparada")))

    async def go():
        release = asyncio.Event()
        agent._current_turn_task = asyncio.create_task(release.wait())
        agent.prepare_engine()
        agent.prepare_engine()  # asked twice, done once
        await asyncio.sleep(0.4)
        assert events == ["preparada"]
        release.set()
        await asyncio.wait_for(agent._engine_preparation, 5)

    asyncio.run(go())
    assert events == ["preparada", "model_selection_changed"]


def test_an_engine_that_did_not_answer_yet_is_not_remembered_as_somebody_else_s(tmp_path, monkeypatch):
    # The window asks for the models while the engine starts: that answer stayed for a minute, so the
    # first message skipped the tool check and waited for the whole model list.
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    (home / "gateway_state.json").write_text(json.dumps({"pid": 4242, "hermes_home": str(home)}))
    up = []

    def respond(_request):
        if not up:
            raise httpx.ConnectError("closed")
        return httpx.Response(200, json={"pid": 4242})

    bridge = make_bridge(tmp_path, respond)
    bridge._gateway_local = None

    async def go():
        first = await bridge.gateway_is_local()
        up.append(True)
        second = await bridge.gateway_is_local()
        await bridge._client.aclose()
        return first, second

    assert asyncio.run(go()) == (False, True)


@pytest.mark.parametrize("folder,expected", [("same", True), ("elsewhere", False)])
def test_a_profile_that_was_moved_still_knows_its_own_engine(tmp_path, monkeypatch, folder, expected):
    # gateway_state.json keeps the folder of its first start; gateway.pid is new at every start.
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    (home / "gateway_state.json").write_text(json.dumps({"pid": 4242, "hermes_home": str(tmp_path / "antes")}))
    (home / "gateway.pid").write_text(json.dumps(
        {"pid": 4242, "hermes_home": str(home if folder == "same" else tmp_path / "elsewhere")}))
    assert bridge_module._local_gateway_matches(4242) is expected
    assert bridge_module._local_gateway_matches(4243) is False


def test_core_prepares_the_engine_when_it_is_ready_and_checks_the_tools_while_it_starts():
    source = (Path(__file__).resolve().parents[1] / "core/agent.py").read_text("utf-8")
    services = source[source.index("async def _run_agent_services"):]
    assert "agent.prepare_tools()" in services and "agent.prepare_engine()" in services
