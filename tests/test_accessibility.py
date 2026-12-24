"""Text size saved like the other preferences, and one window reading each reply aloud."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from core.config import IRISConfig
from core.surface_registry import SurfaceRegistry


@pytest.fixture
def home(monkeypatch, tmp_path):
    from core import config
    monkeypatch.setattr(config, "get_iris_home", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def core(monkeypatch, home):
    from core import websocket_server
    events = []

    async def broadcast(kind, payload):
        events.append((kind, payload))

    monkeypatch.setattr(websocket_server, "broadcast_to_face", broadcast)
    return websocket_server, events


def test_text_size_is_saved_alone_and_reaches_every_open_window(core):
    api, events = core
    IRISConfig(assistant_name="Prueba", render_fps_limit=30).save()
    assert IRISConfig.load().text_size == "normal"
    for size in ("large", "xlarge", "normal"):
        response = asyncio.run(api.save_text_size({"text_size": size}))
        assert json.loads(response.body)["text_size"] == size
        assert events[-1] == ("text_size", {"text_size": size})
        saved = IRISConfig.load()
        assert (saved.text_size, saved.assistant_name, saved.render_fps_limit) == (size, "Prueba", 30)
        assert json.loads(asyncio.run(api.get_config()).body)["text_size"] == size


@pytest.mark.parametrize("payload", [
    {}, {"text_size": "huge"}, {"text_size": 2}, {"text_size": None}, {"text_size": ["large"]},
    {"text_size": "large", "assistant_name": "x"},
])
def test_an_unknown_size_changes_nothing(core, payload):
    api, events = core
    IRISConfig(text_size="large").save()
    with pytest.raises(HTTPException) as error:
        asyncio.run(api.save_text_size(payload))
    assert error.value.status_code == 422
    assert IRISConfig.load().text_size == "large"
    assert events == []


def test_the_wizard_saves_the_same_preference(home):
    from wizard import app as wizard
    IRISConfig(assistant_name="Prueba").save()
    with TestClient(wizard.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)) as client:
        headers = {"Origin": "http://127.0.0.1:8000"}
        assert client.post("/api/save-text-size", json={"text_size": "large"}, headers=headers).status_code == 200
        assert client.post("/api/save-text-size", json={"text_size": "huge"}, headers=headers).status_code == 422
        for name in ("text_size.js", "text_size.css"):
            assert client.get(f"/shared/{name}").status_code == 200
    saved = IRISConfig.load()
    assert (saved.text_size, saved.assistant_name) == ("large", "Prueba")


class Window:
    def __init__(self, host="127.0.0.1"):
        self.client = SimpleNamespace(host=host)
        self.received = []

    async def send_text(self, message):
        self.received.append(json.loads(message))


def _open(registry, client, role, surface_id, **state):
    registry.connect(client)
    registry.register_ready(client, {"surface_id": surface_id, "role": role, "visible": True, "focused": False, **state})


def test_the_window_in_use_reads_the_reply_and_a_phone_never_takes_its_place():
    registry = SurfaceRegistry()
    room, companion, phone = Window(), Window(), Window("192.168.1.20")
    assert registry.announcer_surface_id(local_clients=[]) is None
    _open(registry, room, "face", "room", focused=True)
    _open(registry, companion, "desktop_companion", "companion")
    _open(registry, phone, "face", "phone", focused=True)
    local = [room, companion]
    assert registry.announcer_surface_id(local_clients=local) == "room"
    registry.update_state(room, {"visible": False, "focused": False})
    assert registry.announcer_surface_id(local_clients=local) == "companion"
    registry.disconnect(companion)
    assert registry.announcer_surface_id(local_clients=[room]) == "room"


def test_every_window_receives_the_reply_with_the_same_chosen_reader(monkeypatch):
    from core import websocket_server as api
    registry = SurfaceRegistry()
    room, companion, phone = Window(), Window(), Window("192.168.1.20")
    _open(registry, room, "face", "room")
    _open(registry, companion, "desktop_companion", "companion", focused=True)
    _open(registry, phone, "face", "phone", focused=True)
    monkeypatch.setattr(api, "_surface_registry", registry)
    monkeypatch.setattr(api, "_connected_clients", {room, companion, phone})
    asyncio.run(api.broadcast_to_face("speech_start", {"text": "Hola."}))
    for window in (room, companion, phone):
        assert window.received[-1]["payload"] == {"text": "Hola.", "announce_surface_id": "companion"}
    asyncio.run(api.broadcast_to_face("emotion_change", {"emotion": "happy"}))
    assert "announce_surface_id" not in room.received[-1]["payload"]
