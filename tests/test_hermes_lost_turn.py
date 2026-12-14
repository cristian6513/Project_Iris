"""A conversation held by a turn Hermes lost mid-answer (QA31, 2026-11-28): naming it, recovering it.

The end-to-end check against the packaged Hermes is
``artifacts/turno-perdido-claude-20261129/repro.py`` (a real gateway killed mid-turn).
Here: the code that recognises the refusal, the Core recovery around the worker, the worker's
order of gateway calls (queued messages retired before the lost head is acknowledged) and
the local route.
"""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import sys
import types
from pathlib import Path

import pytest

from core import hermes_lost_turn as lost

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("code, message, expected", [
    ("unknown_execution", "", True),
    ("", "unknown_execution", True),
    ("", "unknown_execution: do not resend accepted input; a turn in this session was lost", True),
    ("  unknown_execution  ", "", True),
    ("session_busy", "unknown_execution is mentioned later", False),
    ("", "boom", False),
    (None, None, False),
])
def test_the_refusal_is_recognised_by_code_or_message(code, message, expected):
    assert lost.is_lost_turn_error(code, message) is expected


# ── Core recovery around the worker ─────────────────────────────────────────


@pytest.fixture
def worker_run(monkeypatch, tmp_path):
    calls = []
    output = {"stdout": ""}

    def fake_run(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, 0, stdout=output["stdout"], stderr="")

    import core.hermes_api_tools as api_tools

    monkeypatch.setattr(api_tools, "_profile_home", lambda profile: tmp_path / (profile or "default"))
    monkeypatch.setattr(lost, "get_hermes_repo", lambda: tmp_path / "hermes")
    monkeypatch.setattr(lost, "hermes_python_prefix", lambda: ["hermes-python"])
    monkeypatch.setattr(lost, "hermes_subprocess_env", lambda: {"PATH": "x"})
    monkeypatch.setattr(lost.subprocess, "run", fake_run)
    return calls, output


def test_recovery_runs_the_worker_in_hermes_python_for_that_session(worker_run, tmp_path):
    calls, output = worker_run
    output["stdout"] = 'noise\nIRIS_LOST_TURN={"ok": true, "lost": 1, "queued": 2, "discarded": 1, "cancelled": 2}\n'
    result = lost.recover_lost_turn("IRIS-iris", "trabajo")
    assert result == {"ok": True, "status": "recovered", "message": lost.MESSAGES["recovered"],
                      "lost": 1, "discarded": 1, "cancelled": 2}
    argv = calls[0]["argv"]
    assert argv[0] == "hermes-python" and argv[2].endswith("hermes_lost_turn_worker.py")
    assert argv[argv.index("--session") + 1] == "IRIS-iris" and "--apply" in argv
    assert calls[0]["env"]["HERMES_HOME"] == str(tmp_path / "trabajo")
    assert "shell" not in calls[0]


@pytest.mark.parametrize("stdout, status", [
    ('IRIS_LOST_TURN={"ok": true, "lost": 0, "queued": 0}', "nothing"),
    ('IRIS_LOST_TURN={"ok": false, "reason": "gateway_unavailable", "state": "absent"}', "gateway_unavailable"),
    ('IRIS_LOST_TURN={"ok": false, "reason": "gateway_error", "error": "GatewayClientError"}', "failed"),
    ("Traceback (most recent call last): ...", "failed"),
    ("IRIS_LOST_TURN={not json", "failed"),
])
def test_every_worker_answer_becomes_a_plain_status(worker_run, stdout, status):
    calls, output = worker_run
    output["stdout"] = stdout
    result = lost.recover_lost_turn("IRIS-iris")
    assert result["status"] == status and result["message"] == lost.MESSAGES[status]
    assert result["ok"] is (status == "nothing")


@pytest.mark.parametrize("session", ["", "a\x00b", "x" * 300, None, 7])
def test_no_valid_conversation_runs_nothing(worker_run, session):
    calls, _ = worker_run
    assert lost.recover_lost_turn(session)["status"] == "no_session"
    assert calls == []


def test_a_worker_that_cannot_start_is_a_failure_not_an_exception(worker_run, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("no python")

    monkeypatch.setattr(lost.subprocess, "run", boom)
    assert lost.recover_lost_turn("IRIS-iris")["status"] == "failed"


# ── The worker's gateway calls (fake Hermes modules) ────────────────────────


def load_worker(monkeypatch, pending, *, states=("ready",), refuse_cancel=False):
    log: list[tuple] = []

    class GatewayClientError(ValueError):
        pass

    class Client:
        async def rpc(self, method, **params):
            log.append((method, params))
            if method == "session.resume":
                return {"session_id": "runtime-1", "pending": pending}
            if method == "prompt.cancel" and refuse_cancel:
                raise GatewayClientError("stale_generation")
            return {"status": "terminal"}

    class Connect:
        def __init__(self, endpoint=None):
            log.append(("connect", endpoint))

        async def __aenter__(self):
            return Client()

        async def __aexit__(self, *exc):
            return False

    discoveries = iter(states)

    def discover(home):
        state = next(discoveries, states[-1])
        log.append(("discover", state))
        return types.SimpleNamespace(state=state, endpoint="ep" if state == "ready" else None)

    modules = {
        "hermes_cli": types.ModuleType("hermes_cli"),
        "hermes_cli.gateway_client": types.SimpleNamespace(GatewayClientError=GatewayClientError, connect_gateway=Connect),
        "hermes_cli.gateway_runtime": types.SimpleNamespace(
            attachable=lambda found: found.endpoint is not None, discover_gateway_endpoint=discover,
            gateway_profile_home=lambda home: home),
        "hermes_constants": types.SimpleNamespace(get_hermes_home=lambda: "home"),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location("lost_turn_worker", ROOT / "core" / "hermes_lost_turn_worker.py")
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(worker.asyncio, "sleep", no_sleep)
    return worker, log


LOST = {"admission_id": "adm-lost", "status": "unknown", "execution_generation": 7}
QUEUED = [{"admission_id": "adm-q1", "status": "queued"}, {"admission_id": "adm-q2", "status": "queued"}]


def test_queued_messages_are_retired_before_the_lost_turn_is_acknowledged(monkeypatch):
    worker, log = load_worker(monkeypatch, [LOST, *QUEUED])
    result = asyncio.run(worker._run("IRIS-iris", apply=True))
    assert result == {"ok": True, "lost": 1, "queued": 2, "discarded": 1, "cancelled": 2}
    calls = [entry for entry in log if entry[0] not in {"connect", "discover"}]
    assert calls[0] == ("session.resume", {"session_id": "IRIS-iris", "omit_messages": True})
    # Acknowledging the head first would let the drain start the queued messages.
    assert [c[0] for c in calls[1:]] == ["prompt.cancel", "prompt.cancel", "prompt.resolve_unknown"]
    assert calls[-1][1] == {"session_id": "runtime-1", "admission_id": "adm-lost", "execution_generation": 7}
    assert ("connect", "ep") in log


def test_a_conversation_without_a_lost_turn_is_left_alone(monkeypatch):
    worker, log = load_worker(monkeypatch, QUEUED)
    result = asyncio.run(worker._run("IRIS-iris", apply=True))
    assert result["lost"] == 0 and result["cancelled"] == 0
    assert [entry[0] for entry in log if entry[0].startswith("prompt.")] == []


def test_without_apply_it_only_reports(monkeypatch):
    worker, log = load_worker(monkeypatch, [LOST, *QUEUED])
    assert asyncio.run(worker._run("IRIS-iris", apply=False))["lost"] == 1
    assert [entry[0] for entry in log if entry[0].startswith("prompt.")] == []


def test_a_gateway_still_starting_is_awaited_and_one_that_is_absent_is_never_started(monkeypatch):
    worker, log = load_worker(monkeypatch, [LOST], states=("starting", "starting", "ready"))
    assert asyncio.run(worker._run("IRIS-iris", apply=True))["discarded"] == 1
    worker, log = load_worker(monkeypatch, [LOST], states=("absent",))
    assert asyncio.run(worker._run("IRIS-iris", apply=True)) == {
        "ok": False, "reason": "gateway_unavailable", "state": "absent"}
    assert not any(entry[0] == "connect" for entry in log)


def test_a_cancel_that_lost_the_race_does_not_stop_the_recovery(monkeypatch):
    worker, log = load_worker(monkeypatch, [LOST, *QUEUED], refuse_cancel=True)
    result = asyncio.run(worker._run("IRIS-iris", apply=True))
    assert result["discarded"] == 1 and result["cancelled"] == 0 and len(result["cancel_errors"]) == 2


# ── The local route ─────────────────────────────────────────────────────────


@pytest.fixture
def route(monkeypatch):
    from fastapi.testclient import TestClient

    from core import websocket_server as server

    seen = []

    class Bridge:
        def route_context(self):
            return {"profile": "trabajo", "session_id": "IRIS-iris"}

    monkeypatch.setattr(server, "_agent_or_503", lambda: types.SimpleNamespace(bridge=Bridge()))

    def fake_recover(session_id, profile=None):
        seen.append((session_id, profile))
        return {"ok": True, "status": "recovered", "message": lost.MESSAGES["recovered"]}

    monkeypatch.setattr(lost, "recover_lost_turn", fake_recover)
    return server.app, TestClient, seen


def test_the_route_recovers_the_active_conversation_from_this_computer_only(route):
    app, TestClient, seen = route
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        assert client.post("/api/hermes/recover-conversation", json={}).status_code == 400
        response = client.post("/api/hermes/recover-conversation", json={"confirm": True})
        assert response.status_code == 200 and response.json()["status"] == "recovered"
        assert response.headers["cache-control"] == "no-store"
    assert seen == [("IRIS-iris", "trabajo")]
    with TestClient(app, base_url="http://127.0.0.1", client=("192.168.1.20", 50000)) as client:
        assert client.post("/api/hermes/recover-conversation", json={"confirm": True}).status_code == 403
    assert len(seen) == 1
