"""Another website cannot show IRIS inside a frame; IRIS Desktop still can (audit 2026-12-20, §3)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import websocket_server as ws
from core.desktop import create_desktop_app

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ("127.0.0.1", 51000)


def ancestors(response) -> set[str]:
    policies = [value for value in response.headers.get_list("content-security-policy") if "frame-ancestors" in value]
    assert len(policies) == 1, response.headers
    return set(re.fullmatch(r"frame-ancestors (.+)", policies[0]).group(1).split())


@pytest.fixture
def room(monkeypatch, tmp_path):
    monkeypatch.setattr(ws.app.router, "routes", list(ws.app.router.routes))
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    monkeypatch.setattr(ws.app.state, "face_dir", None, raising=False)
    ws.mount_static_files(ROOT / "face")
    return TestClient(ws.app, base_url="http://127.0.0.1:8765", client=LOCAL)


@pytest.mark.parametrize("path", ["/face/", "/face/index.html", "/face/js/app.js", "/", "/face/no-existe", "/api/version"])
def test_the_room_only_lets_this_pc_frame_it(room, path):
    response = room.get(path)
    assert ancestors(response) == {"'self'", "http://127.0.0.1:*"}
    assert response.headers["x-frame-options"] == "SAMEORIGIN"


def test_a_page_already_in_the_browser_gets_the_protection_too(room):
    first = room.get("/face/")
    again = room.get("/face/", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304
    assert "'self'" in ancestors(again)


def test_a_store_app_picture_keeps_its_own_policy(room):
    async def picture():
        return ws.Response(b"<svg/>", media_type="image/svg+xml",
                           headers={"Content-Security-Policy": "default-src 'none'; sandbox"})

    ws.app.add_api_route("/api/marco-prueba", picture)
    response = room.get("/api/marco-prueba")
    assert "default-src 'none'; sandbox" in response.headers.get_list("content-security-policy")
    assert ancestors(response)


@pytest.mark.parametrize("path", ["/ui/", "/ui/help.html", "/api/runtime-info", "/shared/os_icons.js"])
def test_the_wizard_only_lets_its_own_origin_frame_it(path):
    from wizard.app import app

    response = TestClient(app, base_url="http://127.0.0.1:8000", client=LOCAL).get(path)
    assert response.status_code == 200
    assert ancestors(response) == {"'self'"}
    assert response.headers["x-frame-options"] == "SAMEORIGIN"


def test_the_desktop_frames_the_wizard_from_its_own_origin_and_the_room_from_127_0_0_1():
    page = (ROOT / "wizard/ui/desktop.html").read_text("utf-8")
    script = (ROOT / "wizard/ui/desktop.js").read_text("utf-8")
    assert '<iframe id="workspace"' in page
    # Relative: the wizard mounted below the desktop's own server.
    assert re.findall(r"frame\.src = (['`][^?]*)", script) == ["`/ui/"]
    assert "url.hostname === '127.0.0.1'" in script  # the only host allowed to be a room


def test_the_desktop_shell_itself_cannot_be_framed_elsewhere(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    client = TestClient(create_desktop_app(), base_url="http://127.0.0.1:9000", client=LOCAL)
    for path in ("/desktop/", "/ui/"):
        response = client.get(path)
        assert response.status_code == 200
        assert ancestors(response) == {"'self'"}


def test_the_container_serves_the_room_with_the_same_protection():
    conf = (ROOT / "docker/nginx.conf").read_text("utf-8")
    assert "add_header Content-Security-Policy \"frame-ancestors 'self'\" always;" in conf
    assert 'add_header X-Frame-Options "SAMEORIGIN" always;' in conf
