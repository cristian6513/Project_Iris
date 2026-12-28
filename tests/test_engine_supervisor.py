"""The AI engine comes back when it dies by itself, and only then (audit 2026-12-20, §4).

The first half runs the wizard's real launcher against a small program that behaves like the engine
(it opens the port, answers /health, dies). The second half drives the supervisor's decisions.
"""

import asyncio
import json
import os
import socket
import stat
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import psutil
import pytest

from core import engine_supervisor as es
from core.config import get_iris_home

PYTHON = getattr(sys, "_base_executable", None) or sys.executable  # the venv launcher adds a process
ENGINE = '''
import json, os, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
here = Path(__file__).parent
with (here / "starts.txt").open("a") as log:
    log.write(f"{os.getpid()}\\n")
mode, _, value = (here / "mode.txt").read_text().partition(":")
if mode == "broken":
    sys.exit(1)
if mode == "slow":
    time.sleep(float(value))
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/crash":
            os._exit(3)
        body = json.dumps({"platform": "hermes-agent", "status": "ok"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
HTTPServer(("127.0.0.1", int((here / "port.txt").read_text())), Handler).serve_forever()
'''


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """The real ``start_gateway`` launching the small program instead of the engine."""
    from wizard import app as wizard

    folder, port = tmp_path / "motor", free_port()
    folder.mkdir()
    script = folder / "engine.py"
    script.write_text(ENGINE, "utf-8")
    (folder / "mode.txt").write_text("ok")
    (folder / "port.txt").write_text(str(port))
    (folder / "starts.txt").write_text("")
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    config = SimpleNamespace(hermes_url=f"http://127.0.0.1:{port}", hermes_security_acknowledged=True)
    monkeypatch.setattr("core.config.IRISConfig.load", lambda *a, **kw: config)
    settings = {"LLM_PROVIDER": "prueba", "LLM_MODEL": "modelo", "API_SERVER_PORT": str(port)}
    config.llm_model = "modelo"
    monkeypatch.setattr("wizard.hermes_config.read_hermes_dotenv", lambda: dict(settings))
    monkeypatch.setattr("wizard.hermes_config._read_env_file", lambda: dict(settings))
    monkeypatch.setattr(wizard, "_provider_preflight", AsyncMock(return_value={
        "error": None, "provider": "prueba", "api_key": "", "env_key": "", "auth_mode": "none",
        "use_oauth": False, "uses_entra": False, "has_key": False, "has_oauth": False,
        "provider_label": "Prueba"}))
    monkeypatch.setattr(wizard, "_hermes_child_env", lambda _extra: dict(os.environ))
    if os.name == "nt":
        monkeypatch.setattr(wizard, "_resolve_hermes_invocation", lambda: ([PYTHON, str(script)], "prueba"))
    else:
        launcher = folder / "hermes"
        launcher.write_text(f'#!/bin/sh\nexec "{PYTHON}" "{script}" "$@"\n')
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setattr(wizard, "resolve_cmd", lambda _name: str(launcher))

    def starts():
        return [int(line) for line in (folder / "starts.txt").read_text().split()]

    def alive():
        found = []
        for pid in starts():
            try:
                process = psutil.Process(pid)
                if str(script) in process.cmdline() and process.status() != psutil.STATUS_ZOMBIE:
                    found.append(pid)
            except psutil.Error:
                pass
        return found

    def crash():
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/crash", timeout=5)
        except OSError:
            pass

    async def stop():
        """«Detener»: what every deliberate stop does before the engine ends."""
        monkeypatch.setattr("core.hermes_service_registry.stop_owned_gateway", None)
        home = tmp_path / "hermes"
        home.mkdir(exist_ok=True)
        for pid in alive():
            (home / "gateway.pid").write_text(json.dumps({"pid": pid}))
        return await wizard._stop_running_gateway()

    monkeypatch.setattr(wizard, "_is_hermes_gateway_command", lambda *parts: str(script) in " ".join(parts))
    yield SimpleNamespace(starts=starts, alive=alive, crash=crash, stop=stop, wizard=wizard,
                          mode=lambda text: (folder / "mode.txt").write_text(text))
    for pid in alive():
        psutil.Process(pid).kill()


class Watch:
    """A supervisor running for real, with short waits, and everything it announced."""

    def __init__(self, **options):
        self.seen = []
        options = {"backoff": (0.05, 0.1, 0.2), "tick": 0.05, "healthy_probe": 0.05, **options}
        self.supervisor = es.EngineSupervisor(announce=self.note, **options)

    async def note(self, state):
        self.seen.append(state)

    async def __aenter__(self):
        self.task = asyncio.create_task(self.supervisor.run())
        return self

    async def __aexit__(self, *_exc):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def until(self, state, timeout=40):
        deadline = time.monotonic() + timeout
        while self.supervisor.state != state:
            assert time.monotonic() < deadline, (state, self.supervisor.public(), self.seen)
            await asyncio.sleep(0.02)

    def states(self):
        return [item["state"] for item in self.seen]


async def started(engine):
    result = json.loads((await engine.wizard.start_gateway()).body)
    assert result["status"] == "success", result


@pytest.mark.asyncio
async def test_a_crashed_engine_comes_back_by_itself(engine):
    await started(engine)
    async with Watch() as watch:
        await watch.until("ready")
        first = engine.alive()
        await asyncio.to_thread(engine.crash)
        await watch.until("restarting")
        await watch.until("ready")
        assert len(engine.starts()) == 2 and len(engine.alive()) == 1
        assert engine.alive() != first
        assert watch.states() == ["ready", "restarting", "ready"]
        assert "intento 1 de 3" in watch.seen[1]["message"]


@pytest.mark.asyncio
async def test_an_engine_that_keeps_dying_is_not_restarted_for_ever(engine):
    await started(engine)
    engine.mode("broken")
    async with Watch() as watch:
        await watch.until("ready")
        await asyncio.to_thread(engine.crash)
        await watch.until("failed")
        await asyncio.sleep(0.6)
        assert len(engine.starts()) == 1 + 3 and engine.alive() == []
        assert watch.supervisor.public()["can_restart"] is True
        assert "«Reiniciar motor»" in watch.supervisor.message
        # The person fixes it and presses the button.
        engine.mode("ok")
        await watch.supervisor.restart_now()
        await watch.until("ready")
        assert len(engine.alive()) == 1


@pytest.mark.asyncio
async def test_stopping_it_on_purpose_leaves_it_stopped(engine):
    await started(engine)
    async with Watch() as watch:
        await watch.until("ready")
        assert (await engine.stop())["stopped"] is True
        await watch.until("off")
        await asyncio.sleep(0.6)
        assert engine.alive() == [] and len(engine.starts()) == 1
        assert "restarting" not in watch.states()


@pytest.mark.asyncio
async def test_stop_also_cancels_a_restart_that_was_waiting(engine):
    await started(engine)
    async with Watch(backoff=(1.0, 1.0)) as watch:
        await watch.until("ready")
        await asyncio.to_thread(engine.crash)
        await watch.until("restarting")
        await engine.stop()
        await watch.until("off")
        await asyncio.sleep(0.5)
        assert len(engine.starts()) == 1


@pytest.mark.asyncio
async def test_a_slow_engine_is_waited_for_and_never_doubled(engine):
    await started(engine)
    engine.mode("slow:2.5")
    async with Watch() as watch:
        await watch.until("ready")
        await asyncio.to_thread(engine.crash)
        while len(engine.starts()) < 2:
            await asyncio.sleep(0.05)
        # Meanwhile two windows open and ask for the engine too.
        answers = await asyncio.gather(engine.wizard.start_gateway(), engine.wizard.start_gateway())
        assert {json.loads(answer.body)["status"] for answer in answers} == {"running"}
        await watch.until("ready")
        assert len(engine.starts()) == 2 and len(engine.alive()) == 1


@pytest.mark.asyncio
async def test_two_windows_and_the_supervisor_start_one_engine(engine):
    await started(engine)
    async with Watch(backoff=(0.01,) * 3) as watch, Watch(backoff=(0.01,) * 3) as other:
        await watch.until("ready")
        await other.until("ready")
        await asyncio.to_thread(engine.crash)
        await asyncio.gather(engine.wizard.start_gateway(), engine.wizard.start_gateway(),
                             watch.supervisor.restart_now(), watch.supervisor.restart_now(),
                             other.supervisor.restart_now())
        await watch.until("ready")
        await other.until("ready")
        await asyncio.sleep(0.4)
        assert len(engine.alive()) == 1 and len(engine.starts()) == 2


@pytest.mark.asyncio
async def test_an_engine_still_opening_its_port_is_not_started_twice(engine):
    engine.mode("slow:3")
    first = asyncio.create_task(engine.wizard._start_gateway_impl())  # past the lock, as after its 90 s
    while not es.engine_running():
        await asyncio.sleep(0.05)
    answer = await engine.wizard.start_gateway()
    assert answer.status_code == 202 and json.loads(answer.body)["code"] == "gateway_runtime_pending"
    assert json.loads((await first).body)["status"] == "success"
    assert len(engine.starts()) == 1


@pytest.mark.asyncio
async def test_a_held_start_lock_is_an_answer_not_an_exception(engine, monkeypatch):
    import contextlib

    @contextlib.asynccontextmanager
    async def busy(_service, timeout=0):
        raise TimeoutError("hermes already has a launch in progress")
        yield

    monkeypatch.setattr("core.service_start_lock.async_service_start_lock", busy)
    for answer in (await engine.wizard.start_gateway(),
                   await engine.wizard.restart_dead_gateway(es.EngineRecord(1, 1.0))):
        body = json.loads(answer.body)
        assert answer.status_code == 202 and body["status"] == "pending" and "launch" not in body["message"]
    assert engine.starts() == []


@pytest.mark.asyncio
async def test_a_launch_failure_never_shows_the_exception(engine, monkeypatch, caplog):
    private = "clave-" + "x" * 24
    monkeypatch.setattr(engine.wizard.subprocess, "Popen",
                        lambda *a, **kw: (_ for _ in ()).throw(OSError(f"api_key={private}")))
    body = (await engine.wizard.start_gateway()).body.decode()
    assert json.loads(body)["code"] == "launch_failed" and private not in body
    assert "OSError" in caplog.text and private not in caplog.text


# ── What it decides ─────────────────────────────────────────────

RECORD = es.EngineRecord(4321, time.time() - 60)


@pytest.fixture
def scene(tmp_path, monkeypatch):
    """A recorded engine this Core saw working and is now dead, and launches that answer what the test says."""
    home = tmp_path / "hermes"
    (home / "state").mkdir(parents=True)
    state = SimpleNamespace(record=RECORD, gone=True, answers=[], launched=[], healthy=False, updating=False,
                            now=1000.0, home=home, serial=0)
    monkeypatch.setattr(es, "read_record", lambda: state.record)
    monkeypatch.setattr(es, "engine_gone", lambda _record: state.gone)

    def forget(record=None):
        if record is None or record == state.record:
            state.record = None

    monkeypatch.setattr(es, "forget_engine", forget)

    async def launch(record):
        state.launched.append(record)
        answer = state.answers.pop(0) if state.answers else {"status": "success"}
        if answer.get("status") == "success" or answer.get("code") in {"gateway_crashed", "gateway_not_listening"}:
            state.serial += 1
            state.record = es.EngineRecord(5000 + state.serial, time.time())
            state.gone = answer.get("code") == "gateway_crashed"
        return answer

    async def healthy():
        return state.healthy

    state.seen = []

    async def note(value):
        state.seen.append(value)

    state.supervisor = es.EngineSupervisor(
        announce=note, launch=launch, relaunch=lambda: launch("relaunch"), healthy=healthy,
        hermes_home=lambda: home, updating=lambda: state.updating, backoff=(1, 5, 20),
        clock=lambda: state.now)
    state.waits = []

    async def wait(seconds):
        state.waits.append(seconds)

    state.supervisor._wait = wait
    state.supervisor._record = RECORD
    return state


@pytest.mark.asyncio
async def test_waits_grow_and_there_is_a_limit(scene):
    scene.answers = [{"status": "error", "code": "gateway_crashed"}] * 9
    for _ in range(8):
        await scene.supervisor.step()
    assert scene.waits == [1, 5, 20] and len(scene.launched) == 3
    assert scene.supervisor.state == "failed"


@pytest.mark.asyncio
async def test_only_a_long_healthy_stretch_restores_the_attempts(scene):
    for expected in (1, 5):
        await scene.supervisor.step()  # restarted
        assert scene.waits[-1] == expected
        scene.healthy = True
        await scene.supervisor.step()
        scene.gone, scene.healthy, scene.now = True, False, scene.now + 30
    scene.gone, scene.healthy = False, True
    await scene.supervisor.step()
    scene.now += es.STABLE_AFTER + 1
    await scene.supervisor.step()
    scene.gone = True
    await scene.supervisor.step()
    assert scene.waits[-1] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["missing_provider", "missing_api_key", "missing_oauth", "security_ack_required"])
async def test_without_a_ready_provider_it_asks_once_and_waits_for_the_person(scene, code):
    scene.answers = [{"status": "error", "code": code, "message": "API_KEY"}]
    for _ in range(4):
        await scene.supervisor.step()
    assert len(scene.launched) == 1 and scene.supervisor.state == "setup"
    assert "Configuración" in scene.supervisor.message and "API_KEY" not in scene.supervisor.message


@pytest.mark.asyncio
async def test_a_first_run_has_nothing_to_supervise(scene):
    scene.record = None
    await scene.supervisor.step()
    assert scene.launched == [] and scene.supervisor.state == "off"


@pytest.mark.asyncio
async def test_an_update_or_an_engine_update_keeps_its_hands_off(scene):
    scene.updating = True
    await scene.supervisor.step()
    assert scene.launched == []
    scene.updating = False
    with scene.supervisor.hold():
        await scene.supervisor.step()
        assert scene.launched == []
    await scene.supervisor.step()
    assert len(scene.launched) == 1


@pytest.mark.asyncio
async def test_a_silent_engine_is_never_cut_automatically(scene):
    scene.gone = False
    await scene.supervisor.step()
    assert scene.supervisor.state == "starting"
    scene.now += es.UNRESPONSIVE_AFTER + 1
    await scene.supervisor.step()
    assert scene.supervisor.state == "unresponsive" and scene.launched == []
    await scene.supervisor.restart_now()
    await scene.supervisor._manual
    assert scene.launched == ["relaunch"] and scene.supervisor.state == "ready"


@pytest.mark.asyncio
async def test_a_blip_of_a_healthy_engine_says_nothing(scene):
    scene.gone, scene.healthy = False, True
    await scene.supervisor.step()
    scene.healthy, scene.now = False, scene.now + 20
    await scene.supervisor.step()
    scene.healthy, scene.now = True, scene.now + 20
    await scene.supervisor.step()
    assert [item["state"] for item in scene.seen] == ["ready"]


@pytest.mark.asyncio
async def test_two_presses_are_one_restart(scene):
    await asyncio.gather(scene.supervisor.restart_now(), scene.supervisor.restart_now())
    await scene.supervisor.restart_now()
    await scene.supervisor._manual
    assert len(scene.launched) == 1 and scene.supervisor.state == "ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,text", [
    ({"status": "error", "code": "gateway_port_conflict"}, "Otro programa"),
    ({"status": "error", "code": "gateway_runtime_conflict"}, "no pude confirmar"),
    ({"status": "error", "code": "local_server_unavailable", "message": "No se detecta Ollama."}, "Ollama"),
    ({"status": "error", "message": "[WinError 5] C:\\secreto"}, "abre Diagnóstico"),
    ({}, "abre Diagnóstico"),
])
async def test_the_person_reads_a_reason_and_a_next_step(scene, answer, text):
    scene.answers = [answer]
    await scene.supervisor.restart_now()
    await scene.supervisor._manual
    public = scene.supervisor.public()
    assert public["state"] == "failed" and public["can_restart"] and text in public["message"]
    assert "WinError" not in json.dumps(public) and "secreto" not in json.dumps(public)


@pytest.mark.asyncio
async def test_a_launcher_exception_is_a_failure_not_a_dead_supervisor(scene):
    scene.supervisor._launch = AsyncMock(side_effect=RuntimeError("token=" + "y" * 20))
    await scene.supervisor.step()
    assert scene.supervisor.state == "restarting"
    for _ in range(4):
        await scene.supervisor.step()
    assert scene.supervisor.state == "failed" and "y" * 20 not in scene.supervisor.message


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["probe", "wait"])
async def test_core_s_shutdown_ends_it_even_if_a_library_swallows_the_cancellation(scene, where):
    reached = asyncio.Event()

    async def swallow(value):
        reached.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            return value  # what wait_for (3.11) and the HTTP client do when they finish at that moment

    if where == "probe":
        scene.gone = False
        scene.supervisor._healthy = lambda: swallow(True)
    else:  # waiting to restart: Core closing must not start an engine
        del scene.supervisor._wait
        scene.supervisor._wake = SimpleNamespace(clear=lambda: None, wait=lambda: swallow(True))
    task = asyncio.create_task(scene.supervisor.run())
    await reached.wait()
    await asyncio.sleep(0)
    task.cancel()
    done, _ = await asyncio.wait({task}, timeout=5)
    assert done and task.cancelled() and scene.launched == []


@pytest.mark.asyncio
async def test_an_engine_somebody_else_started_is_left_alone(scene):
    scene.answers = [{"status": "running", "already_running": True}]
    await scene.supervisor.step()
    await scene.supervisor.step()
    assert scene.record is None and scene.supervisor.state == "off" and len(scene.launched) == 1


def moment(offset):
    return (datetime.fromtimestamp(RECORD.created_at, timezone.utc) + timedelta(seconds=offset)).isoformat()


@pytest.mark.parametrize("life,state,expected", [
    ({"phase": "running", "pid": 1}, {"gateway_state": "running", "updated_at": moment(20)}, False),
    ({"phase": "exited", "exit_code": 0, "exit_reason": "graceful_shutdown", "exited_at": moment(30)}, {}, True),
    ({"phase": "exited", "exit_code": 1, "exit_reason": "graceful_shutdown", "exited_at": moment(30)}, {}, False),
    ({"phase": "exited", "exit_code": 1, "exit_reason": "loop_liveness_watchdog", "exited_at": moment(30)}, {}, False),
    # Written by an earlier engine: it says nothing about this one.
    ({"phase": "exited", "exit_code": 0, "exit_reason": "graceful_shutdown", "exited_at": moment(-30)}, {}, False),
    # Asked to stop and then forced: still on purpose.
    ({"phase": "running"}, {"gateway_state": "draining", "updated_at": moment(30)}, True),
    ({"phase": "running"}, {"gateway_state": "draining", "updated_at": "ayer"}, False),
    ({}, {}, False),
])
def test_an_ordered_close_is_told_apart_from_a_crash(tmp_path, life, state, expected):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "gateway.lifecycle.json").write_text(json.dumps(life), "utf-8")
    (tmp_path / "gateway_state.json").write_text(json.dumps(state), "utf-8")
    assert es.closed_in_order(RECORD, tmp_path) is expected


@pytest.mark.asyncio
async def test_the_engine_s_own_ordered_close_is_respected(scene):
    (scene.home / "state" / "gateway.lifecycle.json").write_text(json.dumps(
        {"phase": "exited", "exit_code": 0, "exit_reason": "graceful_shutdown", "exited_at": moment(10)}), "utf-8")
    await scene.supervisor.step()
    assert scene.launched == [] and scene.record is None and scene.supervisor.state == "off"


def test_the_record_is_only_for_our_own_child(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path))
    assert es.record_engine(os.getpid()) is False and es.read_record() is None
    child = subprocess.Popen([PYTHON, "-c", "import time; time.sleep(60)"])
    try:
        assert es.record_engine(child.pid) is True
        record = es.read_record()
        assert record.pid == child.pid and es.engine_running()
        child.kill()
        child.wait()
        assert es.engine_gone(record) and not es.engine_running()  # Popen still holds the dead process
        es.forget_engine(es.EngineRecord(1, 1.0))
        assert es.read_record() == record
        es.forget_engine()
        assert es.read_record() is None
    finally:
        child.kill()


@pytest.mark.parametrize("text", ["", "{", "[]", '{"pid": true, "created_at": 1}', '{"pid": 5}',
                                  '{"pid": 5, "created_at": NaN}', '{"pid": -1, "created_at": 1}'])
def test_a_damaged_record_supervises_nothing(tmp_path, monkeypatch, text):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path))
    (tmp_path / es.RECORD_NAME).write_text(text, "utf-8")
    assert es.read_record() is None


def test_an_update_stops_the_engine_on_purpose(tmp_path, monkeypatch):
    from core import iris_updates

    monkeypatch.setenv("IRIS_HOME", str(tmp_path))
    order = []
    (tmp_path / es.RECORD_NAME).write_text(json.dumps({"pid": 5, "created_at": 1.0}), "utf-8")
    monkeypatch.setattr("core.process_launcher.stop_iris", lambda: order.append(es.read_record()) or True)
    monkeypatch.setattr("core.hermes_service_registry.stop_owned_gateway", lambda _home: {"stopped": True})
    iris_updates._stop_own_services()
    assert order == [None]


@pytest.mark.parametrize("age,expected", [(10, True), (3600, False)])
def test_a_pending_activation_holds_the_engine_for_a_while(monkeypatch, age, expected):
    from core import iris_install

    started_at = (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat()
    monkeypatch.setattr(iris_install, "find_install", lambda: object())
    monkeypatch.setattr(iris_install, "read_state", lambda _install: {"pending": {"started_at": started_at}})
    assert es.update_in_progress() is expected


# ── Core's routes and what Iris says ────────────────────────────

@pytest.mark.asyncio
async def test_the_routes_answer_the_public_state_and_start_one_restart(scene, monkeypatch):
    from core.websocket_server import app

    monkeypatch.setattr(es, "supervisor", scene.supervisor)
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 5000))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as client:
        assert (await client.get("/api/engine/state")).json()["state"] == "off"
        answer = await client.post("/api/engine/restart", headers={"Origin": "http://127.0.0.1:8765"})
        assert answer.status_code == 202 and answer.json()["state"] == "restarting"
        await scene.supervisor._manual
        assert (await client.get("/api/engine/state")).json()["state"] == "ready"
        refused = await client.post("/api/engine/restart", headers={"Origin": "http://otro.example"})
        assert refused.status_code == 403
        monkeypatch.setattr(es, "supervisor", None)
        idle = await client.post("/api/engine/restart", headers={"Origin": "http://127.0.0.1:8765"})
        assert idle.status_code == 503 and "«Reiniciar motor»" in idle.json()["message"]


def test_iris_says_what_is_happening_to_whoever_writes_meanwhile(scene, monkeypatch):
    from core.fallback import FallbackEngine

    assert "Mientras tanto" in FallbackEngine().process("cuéntame algo")["texto_hablado"]
    monkeypatch.setattr(es, "supervisor", scene.supervisor)
    scene.supervisor.state = "restarting"
    assert "lo estoy reiniciando" in FallbackEngine().process("cuéntame algo")["texto_hablado"]
    scene.supervisor.state = "failed"
    assert "«Reiniciar motor»" in FallbackEngine().process("cuéntame algo")["texto_hablado"]
    assert "Son las" in (time_text := FallbackEngine().process("qué hora es")["texto_hablado"]) or "Es la" in time_text


def test_get_iris_home_is_a_test_profile():
    assert "iris-pruebas-" in str(get_iris_home())
