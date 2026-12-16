"""Audit 2026-12-08: H08 (cross-site GETs), H09 (what a paired phone may read) and H13 (the
WebSocket «launch_wizard»). Real HTTP middleware of Core; synthetic pairing values only."""

from __future__ import annotations

import asyncio
import webbrowser
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core import websocket_server as ws
from core.config import IRISConfig

LAN_PAIR = "PRUEBA-EMPAREJAMIENTO"
NATIVE = "PRUEBA-COMPANION"
LOCAL = ("127.0.0.1", 51000)
PHONE = ("192.168.1.25", 51000)


@pytest.fixture
def core(monkeypatch):
    cfg = IRISConfig.model_construct(lan_access=True, websocket_host="0.0.0.0", lan_pairing_token=LAN_PAIR,
                                     llm_provider="")
    monkeypatch.setattr(IRISConfig, "load", classmethod(lambda cls: cfg))
    monkeypatch.setattr(ws, "is_valid_companion_token", lambda value: value == NATIVE)
    monkeypatch.setattr(ws.app.router, "routes", list(ws.app.router.routes))
    calls = []

    async def probe():
        calls.append("probe")
        return {"ok": True}

    ws.app.add_api_route("/api/h08-probe", probe, methods=["GET", "POST"], include_in_schema=False)
    # The heavy work behind the GETs of H08, replaced so that a test can see whether it ran.
    from core import hermes_commands, hermes_doctor, hermes_runtime

    monkeypatch.setattr(hermes_doctor, "hermes_doctor", lambda: calls.append("doctor") or {"ok": True})
    monkeypatch.setattr(hermes_runtime, "hermes_diagnostics", lambda: calls.append("diagnostics") or {"ok": True})
    monkeypatch.setattr(hermes_commands, "hermes_command_catalogue",
                        lambda refresh=False: calls.append("commands") or {"commands": []})
    monkeypatch.setattr(ws, "_system_update_snapshot", lambda: calls.append("updates") or {"ok": True, "items": []})
    monkeypatch.setattr(ws, "_api_cache", {})
    return SimpleNamespace(calls=calls)


def local(**headers):
    return TestClient(ws.app, base_url="http://127.0.0.1:8765", client=LOCAL, headers=headers)


def phone(**headers):
    return TestClient(ws.app, base_url="http://192.168.1.10:8765", client=PHONE,
                      headers={"X-IRIS-LAN-Token": LAN_PAIR, **headers})


HEAVY = [
    ("/api/hermes/doctor?force=true", "doctor"),
    ("/api/hermes/diagnostics?force=true", "diagnostics"),
    ("/api/hermes/commands?force=true", "commands"),
    ("/api/system-updates/check?force=true", "updates"),
]


# ---------------------------------------------------------------- H08

@pytest.mark.parametrize("path,work", HEAVY)
@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"},  # <img src>
    {"Sec-Fetch-Site": "cross-site", "Origin": "https://pagina.example"},                     # fetch()
    {"Sec-Fetch-Site": "Cross-Site"},
])
def test_h08_another_site_cannot_start_work_with_a_get(core, path, work, headers):
    response = local().get(path, headers=headers)
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    assert core.calls == [], f"{work} must not run for a cross-site request"


@pytest.mark.parametrize("path,work", HEAVY)
@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "same-origin", "Origin": "http://127.0.0.1:8765"},  # IRIS' own page (also WebView2)
    {"Sec-Fetch-Site": "none"},                                            # typed in the address bar
    {},                                                                    # the Tauri shell, skills, scripts
])
def test_h08_iris_pages_and_non_browser_callers_keep_working(core, path, work, headers):
    response = local().get(path, headers=headers)
    assert response.status_code == 200, response.text
    assert core.calls == [work]


def test_h08_covers_every_api_method_but_not_pages_or_preflights(core):
    cross = {"Sec-Fetch-Site": "cross-site"}
    assert local().head("/api/h08-probe", headers=cross).status_code == 403
    assert local().post("/api/h08-probe", headers=cross).status_code == 403
    assert core.calls == []
    # A link to the Face from another site still opens it; only /api/ is covered.
    assert local().get("/", headers=cross).status_code == 200
    preflight = local().options("/api/h08-probe", headers={
        **cross, "Origin": "http://tauri.localhost", "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "X-IRIS-Companion-Token"})
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://tauri.localhost"


def test_h08_the_paired_companion_is_cross_site_and_keeps_working(core):
    companion = {"Origin": "http://tauri.localhost", "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"}
    assert local().get("/api/h08-probe", headers=companion).status_code == 403, "no token, no Companion"
    with_token = {**companion, "X-IRIS-Companion-Token": NATIVE}
    assert local().get("/api/h08-probe", headers=with_token).status_code == 200
    assert local().post("/api/h08-probe", headers=with_token).status_code == 200
    assert local().get("/api/hermes/doctor?force=true", headers=with_token).status_code == 200
    assert core.calls == ["probe", "probe", "doctor"]
    # Another site cannot borrow the Companion's name: a foreign Origin with a token is still refused.
    foreign = {"Origin": "https://pagina.example", "Sec-Fetch-Site": "cross-site", "X-IRIS-Companion-Token": NATIVE}
    assert local().get("/api/h08-probe", headers=foreign).status_code == 403


# ---------------------------------------------------------------- H09

@pytest.mark.parametrize("path", [
    "/api/memory/list", "/api/memory/stats", "/api/hermes/runs", "/api/hermes/runs/run-123",
    "/api/cron/outputs", "/api/cron/jobs", "/api/hermes/delegations/del-123", "/api/hermes/async-agents",
    "/api/kanban/board", "/api/kanban/tasks/t-1", "/api/gateway-status", "/api/gateway-logs",
    "/api/hermes/doctor", "/api/system-metrics", "/api/skills/list", "/api/current-identity",
    "/api/mail/messages/x", "/api/calendar/preferences", "/api/player/library", "/api/notifications",
    "/api/h08-probe",  # a route nobody listed: local-only by default
])
def test_h09_a_paired_phone_cannot_read_what_is_not_on_its_list(core, path):
    for method in ("GET", "HEAD"):
        response = phone().request(method, path)
        assert response.status_code == 403, (method, path, response.text)
    assert phone().get(path).json()["detail"] == "Local administration required"
    assert core.calls == []


@pytest.mark.parametrize("path", ["/api/status", "/api/config", "/api/render-settings", "/api/network-info"])
def test_h09_a_paired_phone_still_reads_what_it_needs(core, path):
    response = phone().get(path)
    assert response.status_code == 200, response.text
    assert LAN_PAIR not in response.text


@pytest.mark.parametrize("path", ["/api/avatar/current", "/api/animation-manifest", "/api/os/theme-image/wallpaper"])
def test_h09_the_avatar_animations_and_theme_reach_the_phone(core, path):
    # Their answer depends on the profile (no avatar file here gives 404); the guard lets them through.
    response = phone().get(path)
    assert response.status_code != 403, response.text


def test_h09_without_pairing_nothing_is_readable(core):
    client = TestClient(ws.app, base_url="http://192.168.1.10:8765", client=PHONE)
    assert client.get("/api/status").status_code == 403
    assert client.get("/api/status").json()["detail"] == "LAN pairing required"


def test_h09_this_pc_reads_everything_as_before(core):
    assert local().get("/api/h08-probe").status_code == 200
    assert local().get("/api/hermes/doctor").status_code == 200


@pytest.mark.parametrize("path,allowed", [
    ("/api/status", True), ("/api/config", True), ("/api/os/theme-image/wallpaper", True),
    ("/api/os/theme-image/login_bg-2", True),
    ("/api/status/", False), ("/API/status", False), ("/api/statusx", False), ("/api/status/../memory/list", False),
    ("/api/os/theme-image/", False), ("/api/os/theme-image/a/b", False), ("/api/os/theme-image/..", False),
    ("/api/os/theme-image/%2e%2e", False), ("/api/os/theme-image/" + "x" * 33, False),
    ("/api/os/fonts", False), ("/api/memory/list", False), ("/api", False),
])
def test_h09_the_list_matches_whole_paths_and_one_plain_segment(path, allowed):
    assert ws._lan_may_read(path) is allowed


# ---------------------------------------------------------------- H13

class Socket:
    def __init__(self, host: str | None) -> None:
        self.client = SimpleNamespace(host=host) if host is not None else None
        self.messages: list[dict] = []

    async def send_json(self, message: dict) -> None:
        self.messages.append(message)


class FakeProcess:
    def __init__(self, args, **options) -> None:
        self.args, self.options, self.code = args, options, None

    def poll(self):
        return self.code


@pytest.fixture
def wizard(monkeypatch):
    started: list[FakeProcess] = []
    opened: list[str] = []

    def popen(args, **options):
        process = FakeProcess(args, **options)
        started.append(process)
        return process

    monkeypatch.setattr(ws.subprocess, "Popen", popen)
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)
    monkeypatch.setattr(ws, "_setup_wizard", None)
    monkeypatch.setattr(ws, "_setup_wizard_started_at", float("-inf"))
    sockets: list[Socket] = []
    yield SimpleNamespace(started=started, opened=opened, sockets=sockets)
    for socket in sockets:
        ws._surface_registry.disconnect(socket)


def send(wizard, socket, section=""):
    wizard.sockets.append(socket)
    payload = {"section": section} if section else {}
    asyncio.run(ws._handle_face_message(socket, {"type": "launch_wizard", "payload": payload}))
    return socket.messages[-1] if socket.messages else None


@pytest.mark.parametrize("host", ["192.168.1.25", "10.0.0.7", "", None])
def test_h13_only_a_window_on_this_pc_can_open_configuration(wizard, host):
    reply = send(wizard, Socket(host))
    assert reply["type"] == "protocol_error"
    assert "equipo principal" in reply["payload"]["message"]
    assert wizard.started == [] and wizard.opened == []


def test_h13_one_process_at_a_time_and_a_new_click_reopens_its_page(wizard, monkeypatch):
    assert send(wizard, Socket("127.0.0.1"))["type"] == "wizard_launched"
    assert len(wizard.started) == 1
    assert wizard.started[0].args[1:] == ["-m", "wizard.app"]
    # A double click while it starts: no second server, no extra page (it opens its own).
    assert send(wizard, Socket("127.0.0.1"))["type"] == "wizard_launched"
    assert len(wizard.started) == 1 and wizard.opened == []
    # Later, while it still runs: its page opens again, still no second server.
    monkeypatch.setattr(ws, "_setup_wizard_started_at", float("-inf"))
    for _ in range(5):
        assert send(wizard, Socket("::1"))["type"] == "wizard_launched"
    assert len(wizard.started) == 1
    assert wizard.opened == ["http://127.0.0.1:8000/ui/"] * 5
    send(wizard, Socket("127.0.0.1"), section="voice")
    assert wizard.opened[-1] == "http://127.0.0.1:8000/ui/?section=voice"
    # Once it has closed, the next click starts a new one.
    wizard.started[0].code = 0
    send(wizard, Socket("127.0.0.1"), section="voice")
    assert len(wizard.started) == 2
    assert wizard.started[1].args[1:] == ["-m", "wizard.app", "--voice"]


def test_h13_a_failed_start_is_reported_and_does_not_block_the_next(wizard, monkeypatch):
    def broken(args, **options):
        raise OSError("sin python")

    monkeypatch.setattr(ws.subprocess, "Popen", broken)
    reply = send(wizard, Socket("127.0.0.1"))
    assert reply["type"] == "wizard_launch_failed"
    assert ws._setup_wizard is None
