"""When IRIS cannot do something, it says why: a blocked permission, a read-only settings file,
a folder in the place of the history, a value that JSON cannot carry."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import stat
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core import desktop_actions, memory_recovery, visual_requests
from core.capability_permissions import CapabilityPermissionStore
from core.config import IRISConfig, get_iris_home, save_error
from core.memory import IRISMemory

windows = pytest.mark.skipif(sys.platform != "win32", reason="the read-only mark stops the save only on Windows")


@pytest.fixture
def server(monkeypatch, tmp_path):
    from core import websocket_server

    monkeypatch.setattr(websocket_server, "_capability_store", CapabilityPermissionStore(tmp_path / "permissions.json"))
    monkeypatch.setattr(websocket_server, "_visual_gates", visual_requests.VisualRequestGates())
    monkeypatch.setattr(websocket_server, "_desktop_gates", desktop_actions.DesktopGates())
    return websocket_server


@pytest.fixture
def client(server):
    return TestClient(server.app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8765",
                      raise_server_exceptions=False)


@pytest.fixture
def read_only():
    IRISConfig.load().save()
    path = get_iris_home() / "config.json"
    os.chmod(path, stat.S_IREAD)
    yield path
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)


# ── A blocked camera or screen ────────────────────────────────────────────


@pytest.mark.parametrize(("source", "capability"), [
    (source, capability) for source, both in visual_requests.PERMISSIONS.items() for capability in both])
def test_a_blocked_source_is_said_instead_of_a_wrong_code(server, source, capability):
    server._capability_store.set_mode(capability, "deny")
    answer = asyncio.run(server._run_visual_request("codigo-inventado", source))
    assert answer["status"] == "permission_denied"
    assert "bloquead" in answer["message"] and "Permisos" in answer["message"]
    assert "código" not in answer["message"] and "hermes" not in answer["message"].lower()


def test_a_wrong_code_is_still_a_wrong_code_when_nothing_is_blocked(server):
    server._capability_store.set_mode("vision.snapshot", "deny")
    assert asyncio.run(server._run_visual_request("codigo-inventado", "screen"))["status"] == "invalid_turn"


def test_a_blocked_source_never_uses_up_the_turns_code(server):
    gate = server._visual_gates.open(origin=None, text="mira", epoch=None, route_token="t", sources=("screen",))
    server._capability_store.set_mode("vision.snapshot", "deny")
    assert asyncio.run(server._run_visual_request(gate.token, "camera"))["status"] == "permission_denied"
    assert not gate.used


@pytest.mark.parametrize("capability", ["desktop.media", desktop_actions.BASE_PERMISSION])
def test_a_blocked_desktop_action_is_said_too(server, capability):
    server._capability_store.set_mode(capability, "deny")
    answer = asyncio.run(server._run_desktop_action("codigo-inventado", {"action": "media.play_pause"}))
    assert answer["status"] == "denied" and "bloqueado en Permisos" in answer["message"]


# ── config.json marked read-only ──────────────────────────────────────────


@windows
def test_a_read_only_config_says_what_to_do(client, read_only):
    before = read_only.read_bytes()
    answer = client.put("/api/text-size", json={"text_size": "large"})
    assert answer.status_code == 500
    detail = answer.json()["detail"]
    assert detail.startswith("No pude guardar el tamaño del texto.") and "solo lectura" in detail
    assert read_only.read_bytes() == before
    os.chmod(read_only, stat.S_IWRITE | stat.S_IREAD)
    assert client.put("/api/text-size", json={"text_size": "large"}).json() == {"text_size": "large"}


@windows
def test_the_wizard_says_it_too(read_only):
    from wizard import app as wizard

    answer = asyncio.run(wizard.save_text_size(wizard.TextSizeUpdate(text_size="large")))
    assert answer.status_code == 500 and "solo lectura" in answer.body.decode("utf-8")


def test_another_failure_keeps_its_own_sentence():
    IRISConfig.load().save()
    for other in (OSError("full"), PermissionError("in use"), ValueError("x")):
        assert save_error(other, "No se guardó.") == "No se guardó."


# ── A folder where the history was ────────────────────────────────────────


def test_a_folder_in_the_place_of_the_history_does_not_stop_iris(tmp_path):
    path = tmp_path / "iris_memory.db"
    path.mkdir()
    (path / "dentro.txt").write_text("sigue aquí", encoding="utf-8")

    async def run():
        memory = IRISMemory(SimpleNamespace(get_memory_db_path=lambda: path))
        await memory.initialize()
        await memory.close()
    asyncio.run(run())
    kept = memory_recovery.copies(tmp_path)
    assert path.is_file() and len(kept) == 1
    assert (kept[0] / "dentro.txt").read_text(encoding="utf-8") == "sigue aquí"
    title, text = memory_recovery.notice_text([{"topic": kept[0].name}])
    assert "historial" in title and kept[0].name in text


def test_a_file_that_cannot_be_opened_is_not_damage(tmp_path):
    error = sqlite3.OperationalError("unable to open database file")
    error.sqlite_errorcode = sqlite3.SQLITE_CANTOPEN
    assert not memory_recovery.is_damage(error, tmp_path / "missing.db")


# ── What JSON cannot carry ────────────────────────────────────────────────


@pytest.mark.parametrize("body", [
    b'{"capability": NaN, "mode": "allow", "confirm": true}',
    b'{"capability": "x", "mode": "allow", "confirm": Infinity}',
    b'{"capability": "\\ud83d", "mode": 5, "confirm": "\\ud800"}',
])
def test_an_impossible_value_is_refused_and_not_a_failure(client, body):
    answer = client.post("/api/capability-center/policy", content=body, headers={"Content-Type": "application/json"})
    assert 400 <= answer.status_code < 500 and answer.json()["detail"]


def test_an_ordinary_refusal_keeps_the_usual_detail(client):
    answer = client.post("/api/capability-center/policy", json={"capability": "x", "mode": 5, "confirm": True})
    assert answer.status_code == 422 and answer.json()["detail"][0]["loc"] == ["body", "mode"]


@pytest.mark.parametrize("effort", [5, True, ["low"], {"a": 1}])
def test_a_reasoning_level_that_is_not_text_is_refused(client, effort):
    assert client.post("/api/hermes-reasoning", json={"effort": effort}).status_code == 400
