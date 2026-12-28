"""«Configura tu IA»: Core says whether the chosen AI can talk, and only when it knows."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import core.websocket_server as ws
import wizard.app as wizard
from core.config import IRISConfig

LOCAL, PHONE = ("127.0.0.1", 51000), ("192.168.1.25", 51000)


@pytest.fixture
def ask(monkeypatch):
    state = SimpleNamespace(found={"ready": True, "code": "", "message": ""}, alive=False, url="http://127.0.0.1:8642")

    async def readiness():
        return state.found

    async def health(_url):
        return {"ok": state.alive}

    monkeypatch.setattr(IRISConfig, "load", classmethod(lambda cls: IRISConfig.model_construct(
        hermes_url=state.url, lan_access=False, websocket_host="127.0.0.1")))
    monkeypatch.setattr(wizard, "_ai_readiness", readiness)
    monkeypatch.setattr("wizard.health_check.check_gateway_health", health)

    def call(peer=LOCAL):
        return TestClient(ws.app, base_url="http://127.0.0.1:8765", client=peer).get("/api/ai-readiness")

    state.call = call
    return state


def missing(code):
    return {"ready": False, "code": code, "message": "Falta algo."}


@pytest.mark.parametrize("code", ["missing_provider", "missing_api_key", "missing_oauth"])
def test_what_is_missing_reaches_the_home(ask, code):
    ask.found = missing(code)
    reply = ask.call()
    assert reply.json() == ask.found
    assert "no-store" in reply.headers["cache-control"]


def test_a_ready_ai_is_said(ask):
    assert ask.call().json()["ready"] is True


@pytest.mark.parametrize("code, ready", [("missing_provider", None), ("missing_api_key", None), ("missing_oauth", False)])
def test_an_engine_that_answers_was_set_up_elsewhere(ask, code, ready):
    ask.found, ask.alive = missing(code), True
    assert ask.call().json()["ready"] is ready


def test_a_remote_engine_keeps_its_own_ai(ask):
    ask.found, ask.url = missing("missing_provider"), "http://192.168.1.40:8642"
    assert ask.call().json()["ready"] is None


def test_a_phone_does_not_read_it(ask):
    assert ask.call(PHONE).status_code in {401, 403}


@pytest.mark.asyncio
@pytest.mark.parametrize("section, flag", [("ai", ["--ai"]), ("voice", ["--voice"]), ("", [])])
async def test_the_button_opens_that_step_of_the_setup(monkeypatch, section, flag):
    started = []
    monkeypatch.setattr(ws, "_setup_wizard", None)
    monkeypatch.setattr(ws.subprocess, "Popen", lambda args, **options: started.append(args) or SimpleNamespace(poll=lambda: None))
    assert await ws._open_setup_wizard(section) == "started"
    assert started[0][3:] == flag
