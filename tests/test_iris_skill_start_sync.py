"""Core's start keeps the iris-os skill in Hermes' profile equal to the installed IRIS OS.

QA32 (2026-12-01): only the wizard synced it, so the user's profile still had 0.6.1 of
2026-11-05 (invalid YAML, no desktop actions) under IRIS 0.9.11, and the turn contexts named
``.../skills/iris-os/scripts/desktop_action.py``, which did not exist there.

Every test uses a temporary Hermes home. tests/conftest.py also points the module's default
home at a folder that does not exist, so nothing here can reach the real profile.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import core.iris_skill_lifecycle as lifecycle

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".hermes" / "skills" / "iris-os"
LOCAL_URL = "http://127.0.0.1:8642"


def _old_bundle(tmp_path: Path) -> Path:
    """0.6.1 as the user's profile had it: no desktop actions, unquoted «: » in its description."""
    old = tmp_path / "bundles" / "iris-os"
    shutil.copytree(SOURCE, old, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (old / "scripts" / "desktop_action.py").unlink()
    (old / "references" / "desktop.md").unlink()
    text = (old / "SKILL.md").read_bytes().decode("utf-8")
    text = re.sub(r"(?m)^version: .*$", "version: 0.6.1", text, count=1)
    text = re.sub(r"(?m)^description: .*$", "description: Iris OS: apps y música", text, count=1)
    (old / "SKILL.md").write_bytes(text.encode("utf-8"))
    return old


def _profile(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(lifecycle, "get_hermes_home", lambda: home)
    return home


def _snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    return {path.relative_to(folder).as_posix(): (path.stat().st_mtime_ns, path.stat().st_size)
            for path in folder.rglob("*")}


def _left_in(skills: Path) -> list[str]:
    """What the sync left beside the skill, without the record where the engine keeps its locks."""
    return sorted(path.name for path in skills.iterdir() if not path.name.startswith(".usage.json"))


def _agent(hermes_url: str = LOCAL_URL):
    from core.agent import IRISAgent

    agent = IRISAgent.__new__(IRISAgent)  # only what the start's skill sync reads
    agent.config = SimpleNamespace(hermes_url=hermes_url)
    agent._skill_prompt_refresh = None
    return agent


def _start(agent) -> dict:
    async def run():
        result = await agent._sync_iris_skill()
        if agent._skill_prompt_refresh is not None:
            await agent._skill_prompt_refresh
        return result

    return asyncio.run(run())


@pytest.fixture
def refreshes(monkeypatch) -> list[str]:
    calls: list[str] = []

    def fake():
        calls.append("refresh")
        return {"ok": True, "status": "requested", "detail": ""}

    monkeypatch.setattr(lifecycle, "request_prompt_refresh", fake)
    return calls


def _doctor_check(home: Path) -> dict:
    from core.hermes_doctor import _iris_skill_check

    return _iris_skill_check(home)


def test_start_replaces_a_stale_managed_copy(tmp_path, monkeypatch, refreshes):
    home = _profile(tmp_path, monkeypatch)
    destination = home / "skills" / "iris-os"
    assert lifecycle._sync_skill(_old_bundle(tmp_path), destination)["status"] == "installed"
    (destination / "scripts" / "__pycache__").mkdir()  # left by Hermes running a script
    (destination / "scripts" / "__pycache__" / "app_action.cpython-311.pyc").write_bytes(b"x")
    stale = _doctor_check(home)
    assert stale["status"] == "warning" and "tiene 0.6.1" in stale["summary"]
    assert lifecycle.inspect_iris_skill(hermes_home=home)["state"] == "stale"

    result = _start(_agent())

    assert result["status"] == "installed"
    assert (destination / "scripts" / "desktop_action.py").is_file()
    assert (destination / "references" / "desktop.md").is_file()
    assert not (destination / "scripts" / "__pycache__").exists()
    assert (destination / "SKILL.md").read_bytes() == (SOURCE / "SKILL.md").read_bytes()
    marker = json.loads((destination / ".iris-managed.json").read_text(encoding="utf-8"))
    assert marker == {"name": "iris-os", "digest": lifecycle._bundle_digest(SOURCE)}
    assert _left_in(destination.parent) == ["iris-os"]  # no staged/backup
    assert refreshes == ["refresh"]  # open conversations rebuild their prompt; no gateway restart
    assert lifecycle.last_start_sync()["status"] == "installed"
    current = _doctor_check(home)
    assert current["status"] == "ok" and lifecycle.inspect_iris_skill(hermes_home=home)["state"] == "current"
    # The turn contexts name scripts by this path: it now exists.
    assert (lifecycle.installed_iris_skill_dir() / "scripts" / "desktop_action.py").is_file()


def test_start_leaves_a_current_copy_alone(tmp_path, monkeypatch, refreshes):
    home = _profile(tmp_path, monkeypatch)
    assert lifecycle.sync_iris_skill_to_hermes(hermes_home=home)["status"] == "installed"
    destination = home / "skills" / "iris-os"
    before = _snapshot(destination)

    result = _start(_agent())

    assert result == {"ok": True, "status": "current", "detail": "La skill iris-os ya está actualizada."}
    assert _snapshot(destination) == before
    assert _left_in(destination.parent) == ["iris-os"]
    assert refreshes == []
    assert lifecycle.last_start_sync()["status"] == "current"


def test_start_never_overwrites_a_foreign_skill(tmp_path, monkeypatch, refreshes):
    home = _profile(tmp_path, monkeypatch)
    foreign = home / "skills" / "iris-os"
    foreign.mkdir(parents=True)
    (foreign / "SKILL.md").write_bytes(b"---\nname: iris-os\nauthor: another-user\nversion: 9.9\n---\nmine\n")
    before = _snapshot(foreign)

    result = _start(_agent())

    assert result["status"] == "conflict" and not result["ok"]
    assert _snapshot(foreign) == before
    assert not (foreign / ".iris-managed.json").exists()
    assert refreshes == []
    check = _doctor_check(home)
    assert check["status"] == "warning" and "no instaló" in check["summary"]
    assert check["meta"]["installed_version"] == "9.9" and check["meta"]["start_sync"]["status"] == "conflict"


def test_start_reports_a_missing_bundle(tmp_path, monkeypatch, refreshes, caplog):
    home = _profile(tmp_path, monkeypatch)
    destination = home / "skills" / "iris-os"
    lifecycle._sync_skill(_old_bundle(tmp_path), destination)
    before = _snapshot(destination)
    monkeypatch.setattr(lifecycle, "bundled_iris_skill_source", lambda: None)

    with caplog.at_level("WARNING", logger="IRIS"):
        result = _start(_agent())

    assert result == {"ok": False, "status": "unavailable", "detail": "La skill incluida no está disponible."}
    assert _snapshot(destination) == before  # the old copy is kept rather than removed
    assert refreshes == []
    assert lifecycle.last_start_sync()["status"] == "unavailable"
    assert any("unavailable" in record.getMessage() for record in caplog.records)
    check = _doctor_check(home)
    assert check["status"] == "error" and "no incluye su skill" in check["summary"]
    assert "Hermes" not in check["summary"] + check["recommendation"]  # the UI says «motor de IA»


def test_an_incomplete_bundle_is_never_installed(tmp_path, monkeypatch):
    partial = tmp_path / "share" / "iris-os"
    shutil.copytree(SOURCE, partial, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (partial / "scripts" / "desktop_action.py").unlink()
    monkeypatch.setattr(lifecycle, "_source_candidates", lambda name="iris-os": [partial])
    assert lifecycle.bundled_iris_skill_source() is None
    monkeypatch.setattr(lifecycle, "_source_candidates", lambda name="iris-os": [partial, SOURCE])
    assert lifecycle.bundled_iris_skill_source() == SOURCE


def test_start_skips_a_profile_that_does_not_exist_yet(tmp_path, monkeypatch, refreshes):
    home = tmp_path / "hermes"
    monkeypatch.setattr(lifecycle, "get_hermes_home", lambda: home)

    result = _start(_agent())

    assert result["status"] == "skipped" and not home.exists()  # the wizard creates the profile
    assert refreshes == []
    assert _doctor_check(home)["status"] == "info"


def test_a_remote_gateway_leaves_the_local_profile_alone(tmp_path, monkeypatch, refreshes):
    home = _profile(tmp_path, monkeypatch)
    destination = home / "skills" / "iris-os"
    lifecycle._sync_skill(_old_bundle(tmp_path), destination)
    before = _snapshot(destination)

    result = _start(_agent("http://192.168.1.20:8642"))

    assert result["status"] == "remote"
    assert _snapshot(destination) == before
    assert refreshes == []
    assert _doctor_check(home)["status"] == "info"


def test_a_failed_sync_is_reported_without_paths(tmp_path, monkeypatch, refreshes, caplog):
    home = _profile(tmp_path, monkeypatch)
    secret = str(home / "skills" / "iris-os")

    def busy(source, destination):
        raise PermissionError(13, "Acceso denegado", secret)

    monkeypatch.setattr(lifecycle, "_sync_skill", busy)
    with caplog.at_level("WARNING", logger="IRIS"):
        result = _start(_agent())

    assert result["status"] == "error" and "Acceso denegado" in result["detail"]
    assert tmp_path.name not in result["detail"]
    assert all(tmp_path.name not in record.getMessage() for record in caplog.records)
    assert refreshes == []
    check = _doctor_check(home)  # nothing was installed: the copy is missing
    assert check["status"] == "warning" and "Acceso denegado" in check["detail"]
    assert tmp_path.name not in json.dumps(check, ensure_ascii=False)


def test_tests_never_resolve_the_real_hermes_profile(tmp_path_factory):
    """tests/conftest.py: without ``real_iris_skill_sync`` the default home is a missing tmp folder."""
    home = lifecycle.get_hermes_home()
    assert tmp_path_factory.getbasetemp() in home.parents and not home.exists()
    local = os.environ.get("LOCALAPPDATA")
    if local:
        assert Path(local) / "hermes" not in (home, *home.parents)
    assert lifecycle.sync_iris_skill_at_start()["status"] == "skipped" and not home.exists()
    assert lifecycle.request_prompt_refresh()["detail"] == "pruebas"


@pytest.mark.real_iris_skill_sync
def test_prompt_refresh_uses_hermes_own_command(tmp_path, monkeypatch):
    """Hermes 0.23.3 replays a continuing session's stored prompt; its own ``sessions
    refresh-prompts`` makes each one rebuild it once, with the gateway running."""
    from core import hermes_runtime

    _profile(tmp_path, monkeypatch)
    calls = []

    def fake_cli(args, *, timeout=30, cwd=None):
        calls.append((list(args), timeout))
        return {"success": answer, "returncode": 0 if answer else 2, "stdout": "", "error": ""}

    monkeypatch.setattr(hermes_runtime, "run_hermes_cli", fake_cli)
    answer = True
    assert lifecycle.request_prompt_refresh()["status"] == "requested"
    answer = False
    assert lifecycle.request_prompt_refresh()["status"] == "failed"
    assert calls == [(["sessions", "refresh-prompts", "--json"], 60)] * 2


def test_a_failed_prompt_refresh_never_breaks_the_start(tmp_path, monkeypatch, caplog):
    home = _profile(tmp_path, monkeypatch)
    lifecycle._sync_skill(_old_bundle(tmp_path), home / "skills" / "iris-os")

    def broken():
        raise OSError("Hermes CLI was not found")

    monkeypatch.setattr(lifecycle, "request_prompt_refresh", broken)
    with caplog.at_level("INFO", logger="IRIS"):
        assert _start(_agent())["status"] == "installed"
    assert any("prompt refresh" in record.getMessage() and "OSError" in record.getMessage()
               for record in caplog.records)
