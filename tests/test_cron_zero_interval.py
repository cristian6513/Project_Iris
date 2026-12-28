"""«every 0m»: the AI engine accepts it and runs the routine every minute, spending AI (2026-12-22)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException

import core.hermes_cron as cron
import core.websocket_server as server


@pytest.fixture
def engine(monkeypatch, tmp_path):
    """The engine's tool is never started: reaching it is what is recorded."""
    reached = []

    def run(*args, **kwargs):
        reached.append(kwargs["input"])
        return type("Done", (), {"returncode": 0, "stdout": '{"success": true}', "stderr": ""})()

    monkeypatch.setattr(cron, "_hermes_repo", lambda: tmp_path)
    monkeypatch.setattr(cron, "hermes_python_prefix", lambda *args: ["python"])
    monkeypatch.setattr(cron, "hermes_subprocess_env", dict)
    monkeypatch.setattr(cron.subprocess, "run", run)
    return reached


ZERO = ["every 0m", "Every 0 Minutes", " every  00h ", "0m", "0 hours", "every 0d", "EVERY 0MIN"]
FINE = ["every 1m", "every 10m", "30m", "in 0m", "in 30m", "every day at 9:00", "every monday 9am",
        "0 9 * * *", "0 0 * * 0", "2026-12-24T08:00:00", "every hour", "10d"]


@pytest.mark.parametrize("schedule", ZERO)
def test_a_routine_that_would_never_stop_is_refused_on_create_and_on_edit(engine, schedule):
    for request in (server.cron_create({"prompt": "di hola", "schedule": schedule}),
                    server.cron_update("abc", {"schedule": schedule})):
        with pytest.raises(HTTPException) as refused:
            asyncio.run(request)
        assert refused.value.status_code == 400
        assert "se repetiría sin parar" in refused.value.detail and "every 1h" in refused.value.detail
    assert engine == []


@pytest.mark.parametrize("schedule", FINE)
def test_every_other_schedule_reaches_the_engine(engine, schedule):
    asyncio.run(server.cron_create({"prompt": "di hola", "schedule": schedule}))
    asyncio.run(server.cron_update("abc", {"schedule": schedule}))
    assert len(engine) == 2


def test_the_other_actions_are_untouched(engine):
    asyncio.run(server.cron_update("abc", {"name": "otro nombre"}))
    asyncio.run(server.cron_pause("abc", {}))
    asyncio.run(server.cron_remove("abc"))
    assert len(engine) == 3
    for strange in (None, 0, ["every 0m"], ""):
        assert not cron.repeats_without_pause(strange)


def test_iris_is_told_not_to_ask_for_it():
    """In the chat she uses the engine's own tool, which never passes through IRIS OS."""
    skill = Path(__file__).resolve().parents[1] / ".hermes/skills/iris-os/SKILL.md"
    assert "`every 0m`" in skill.read_text("utf-8")
