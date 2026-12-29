"""Diagnóstico with an engine that answers slowly (review of 2026-12-28).

`hermes status` takes 7-10 s on its own and Diagnóstico runs five commands at once: with a limit of
10 s, a healthy IRIS said «Hermes con errores · 1 crítico». Running out of time is not a failure while
the engine's service answers, the screen does not wait more than one limit, and such a report is
never kept.
"""

from __future__ import annotations

import re
import time

import pytest

from core import hermes_compatibility, hermes_doctor, hermes_runtime, websocket_server

GOOD = {"success": True, "returncode": 0, "output": "Gateway: running\nNo scheduled jobs", "error": "", "timed_out": False}
BROKEN = {**GOOD, "success": False, "returncode": 1, "output": "", "error": "boom"}
LATE = {**BROKEN, "returncode": None, "timed_out": True}


@pytest.fixture
def report(tmp_path, monkeypatch):
    repo = tmp_path / "hermes-agent"
    repo.mkdir()
    (tmp_path / "config.yaml").write_text("agent: {}\n", encoding="utf-8")
    from core.iris_skill_lifecycle import sync_iris_skill_to_hermes

    sync_iris_skill_to_hermes(hermes_home=tmp_path)
    for name, value in {"get_hermes_home": tmp_path, "get_hermes_repo": repo, "get_hermes_config_path": tmp_path / "config.yaml",
                        "get_hermes_env_path": tmp_path / ".env", "resolve_hermes_cli": "engine.exe"}.items():
        monkeypatch.setattr(hermes_doctor, name, lambda value=value: value)
    monkeypatch.setattr(hermes_doctor, "_kanban_probe", lambda: {"success": True, "error": "", "counts": {}, "task_count": 0})
    monkeypatch.setattr(hermes_doctor, "hermes_compatibility", lambda **_: {
        "overall_status": "ready", "summary": {"label": "Compatible", "headline": "Listo."}, "checks": [], "recommendations": []})

    def run(results=None, service=True):
        monkeypatch.setattr(hermes_doctor, "run_hermes_cli", lambda args, timeout=0: dict((results or {}).get(args[0], GOOD)))
        monkeypatch.setattr(hermes_doctor, "_service_answers", lambda: service)
        return hermes_doctor.hermes_doctor()

    return run


def _check(result, name):
    return next(item for item in result["checks"] if item["id"] == name)


def test_a_late_status_of_a_working_engine_is_no_error(report):
    result = report({"status": LATE})
    assert _check(result, "status")["status"] == "info"
    assert result["overall_status"] == "ready"
    assert result["summary"]["critical_count"] == result["summary"]["warning_count"] == 0
    assert result["incomplete"] is True


def test_every_command_late_with_the_service_down_is_a_warning(report):
    result = report(dict.fromkeys(["--version", "status", "cron", "skills", "mcp"], LATE), service=False)
    assert result["overall_status"] == "warning"
    assert result["summary"]["critical_count"] == 0
    assert _check(result, "gateway")["status"] == "warning"


def test_a_command_that_really_fails_stays_an_error(report):
    result = report({"status": BROKEN})
    assert _check(result, "status")["status"] == "error"
    assert result["overall_status"] == "error" and result["incomplete"] is False


def test_no_advice_asks_for_a_command_an_installed_iris_does_not_have(report):
    for state in (GOOD, BROKEN, LATE):
        for service in (True, False, None):
            result = report(dict.fromkeys(["--version", "status", "cron", "skills", "mcp"], state), service=service)
            texts = [str(value) for item in result["checks"] for value in (item["label"], item["summary"], item["recommendation"])]
            texts += [str(value) for value in result["summary"].values()] + [str(item) for item in result["recommendations"]]
            for text in texts:
                assert not re.search(r"`|\bhermes [a-z]", text), text
                assert "Hermes" not in text, text


def test_the_screen_waits_one_limit_however_slow_the_engine_is(monkeypatch):
    monkeypatch.setattr(hermes_doctor, "COMMANDS_WAIT_S", 0.2)
    monkeypatch.setattr(hermes_doctor, "_service_answers", lambda: True)
    monkeypatch.setattr(hermes_doctor, "run_hermes_cli",
                        lambda args, timeout: (time.sleep(1.2), dict(GOOD))[1] if args == ["status"] else dict(GOOD))
    begin = time.monotonic()
    results, service = hermes_doctor._run_commands({"status": ["status"], "version": ["--version"]})
    assert time.monotonic() - begin < 1
    assert results["status"]["timed_out"] is True and results["version"]["success"] is True
    assert service is True


def test_a_command_that_ran_out_of_time_says_so(monkeypatch):
    import subprocess

    def late(*args, **kwargs):
        raise subprocess.TimeoutExpired("engine", 1)

    monkeypatch.setattr(hermes_runtime, "resolve_hermes_cli", lambda: "engine.exe")
    monkeypatch.setattr(hermes_runtime.subprocess, "run", late)
    assert hermes_runtime.run_hermes_cli(["status"], timeout=1)["timed_out"] is True


def test_a_report_cut_short_is_shown_and_never_kept():
    key = "test:doctor-slow"
    try:
        websocket_server._cache_set(key, {"incomplete": False, "n": 1})
        assert websocket_server._cache_get(key, 60)["n"] == 1
        assert websocket_server._cache_set(key, {"incomplete": True, "n": 2})["n"] == 2
        assert websocket_server._cache_get(key, 60) is None, "neither the late one nor the older one"
    finally:
        websocket_server._api_cache.pop(key, None)


def test_a_late_version_is_not_a_broken_installation(tmp_path, monkeypatch):
    repo = tmp_path / "hermes-agent"
    (repo / "hermes_cli").mkdir(parents=True)
    (tmp_path / "config.yaml").write_text("agent: {}\n", encoding="utf-8")
    monkeypatch.setattr(hermes_compatibility, "resolve_hermes_cli", lambda: "engine.exe")
    monkeypatch.setattr(hermes_compatibility, "get_hermes_home", lambda: tmp_path)
    monkeypatch.setattr(hermes_compatibility, "get_hermes_repo", lambda: repo)
    monkeypatch.setattr(hermes_compatibility, "get_hermes_config_path", lambda: tmp_path / "config.yaml")
    result = hermes_compatibility.hermes_compatibility(version_result=dict(LATE))
    version = next(item for item in result["checks"] if "ersión" in item["label"])
    assert version["status"] == "info"
    assert "tardó" in version["summary"]
