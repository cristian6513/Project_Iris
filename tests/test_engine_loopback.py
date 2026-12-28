"""The AI engine's API stays on 127.0.0.1, also in profiles that older versions opened to the network
(audit 2026-12-20, §3)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path

import pytest
from test_engine_contract import pinned_engine

import wizard.app as wizard_app
from core.hermes_runtime import hermes_subprocess_env
from scripts.verify_hermes_contract import isolated_environment
from wizard.hermes_config import ensure_engine_loopback, read_hermes_dotenv


@pytest.fixture
def profile(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


@pytest.mark.parametrize("line", [
    "API_SERVER_HOST=0.0.0.0", 'API_SERVER_HOST="0.0.0.0"', "API_SERVER_HOST=::", "API_SERVER_HOST=192.168.1.20",
    "API_SERVER_HOST=100.90.1.2", "API_SERVER_HOST=mi-pc", "API_SERVER_HOST=0.0.0.0 # para el movil",
    "API_SERVER_HOST=127.0.0.1\nAPI_SERVER_HOST=0.0.0.0", "export API_SERVER_HOST=0.0.0.0",
])
def test_an_engine_open_to_the_network_comes_back_and_the_rest_of_the_file_stays(profile, line):
    (profile / ".env").write_text(f"# mis notas\nAPI_SERVER_KEY=sintetica\n{line}\nOTRA=valor\n", "utf-8", newline="\n")
    assert ensure_engine_loopback() == "written"
    text = (profile / ".env").read_text("utf-8")
    assert read_hermes_dotenv()["API_SERVER_HOST"] == "127.0.0.1"
    assert [row for row in text.splitlines() if row.endswith("API_SERVER_HOST=127.0.0.1")]
    assert text.startswith("# mis notas\nAPI_SERVER_KEY=sintetica\n") and "\nOTRA=valor\n" in text
    # Hermes keeps the last assignment of a name.
    last = [row for row in text.splitlines() if "API_SERVER_HOST=" in row][-1]
    assert last == "API_SERVER_HOST=127.0.0.1"
    assert ensure_engine_loopback() == "kept"
    assert (profile / ".env").read_text("utf-8") == text


@pytest.mark.parametrize("text", ["API_SERVER_KEY=x\n", "API_SERVER_HOST=\n", "API_SERVER_HOST=127.0.0.1\n",
                                  "API_SERVER_HOST=localhost\n", "API_SERVER_HOST=::1\n"])
def test_a_local_engine_is_not_rewritten(profile, text):
    (profile / ".env").write_text(text, "utf-8", newline="\n")
    assert ensure_engine_loopback() == "kept"
    assert (profile / ".env").read_text("utf-8") == text


def test_a_profile_without_env_is_left_alone(profile):
    assert ensure_engine_loopback() == "absent"
    assert not (profile / ".env").exists()


def test_every_engine_process_is_told_to_listen_here(monkeypatch):
    # It beats a host written in config.yaml when the .env says nothing.
    monkeypatch.setenv("API_SERVER_HOST", "0.0.0.0")
    assert hermes_subprocess_env()["API_SERVER_HOST"] == "127.0.0.1"


# ── C:\etc\hermes: any account of the PC can create it (evaluation of Hermes 1.1.0, 2026-12-24) ──

@pytest.mark.skipif(os.name != "nt", reason="only on Windows can another account create /etc/hermes")
@pytest.mark.parametrize("inherited", [None, "", "  "])
def test_the_engine_does_not_obey_a_folder_of_another_windows_account(monkeypatch, inherited):
    if inherited is None:
        monkeypatch.delenv("HERMES_MANAGED_DIR", raising=False)
    else:
        monkeypatch.setenv("HERMES_MANAGED_DIR", inherited)
    folder = Path(hermes_subprocess_env()["HERMES_MANAGED_DIR"])
    assert folder.is_absolute() and not folder.is_dir()
    assert folder.parent.is_file()  # below a file, so nobody can create it, the AI included
    with pytest.raises(OSError):
        folder.mkdir(parents=True)


def test_a_policy_folder_set_by_an_administrator_is_kept(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_MANAGED_DIR", str(tmp_path))
    assert hermes_subprocess_env()["HERMES_MANAGED_DIR"] == str(tmp_path)


@pytest.mark.skipif(os.name != "nt", reason="elsewhere the markers of the Docker image are read")
def test_the_pinned_engine_reads_no_marker_from_that_folder_either(tmp_path):
    root, python = pinned_engine()
    probe = (
        "import json, sys; sys.path.insert(0, sys.argv[1])\n"
        "from hermes_cli import browser_runtime as b, image_provenance as p, managed_scope as m\n"
        "assert b.__file__.startswith(sys.argv[1])\n"
        "print(json.dumps([str(b.BAKED_EXECUTABLE_FILE), str(p.IMAGE_PROVENANCE_PATH), sys.executable,"
        " b._baked_executable(), p.read_image_provenance() is None, m.get_managed_dir() is None]))"
    )
    env = {**isolated_environment(tmp_path), "HERMES_MANAGED_DIR": hermes_subprocess_env()["HERMES_MANAGED_DIR"]}
    done = subprocess.run([str(python), "-B", "-X", "utf8", "-c", probe, str(root)], env=env, cwd=tmp_path,
                          capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    browser, image, executable, baked, no_image, no_scope = json.loads(done.stdout.splitlines()[-1])
    assert Path(browser).parent == Path(image).parent == Path(executable)
    assert baked is None and no_image and no_scope


def _start(monkeypatch, order, stop=None):
    async def stopped():
        order.append("stop")
        return stop or {"stopped": True}

    async def launched():
        order.append(read_hermes_dotenv().get("API_SERVER_HOST"))
        return wizard_app.JSONResponse({"status": "success"})

    monkeypatch.setattr(wizard_app, "_stop_running_gateway", stopped)
    monkeypatch.setattr(wizard_app, "_start_gateway_impl", launched)
    return json.loads(asyncio.run(wizard_app.start_gateway()).body)


def test_the_next_start_of_an_open_install_corrects_it_and_restarts_the_running_engine(profile, monkeypatch):
    (profile / ".env").write_text("API_SERVER_HOST=0.0.0.0\n", "utf-8")
    order = []
    assert _start(monkeypatch, order)["status"] == "success"
    assert order == ["stop", "127.0.0.1"]
    order.clear()
    _start(monkeypatch, order)
    assert order == ["127.0.0.1"]  # nothing is stopped again


def test_a_local_install_never_restarts_its_engine(profile, monkeypatch):
    (profile / ".env").write_text("API_SERVER_KEY=x\n", "utf-8")
    order = []
    _start(monkeypatch, order)
    assert order == [None]


def test_a_file_that_cannot_be_written_never_stops_iris_and_never_reaches_the_log(profile, monkeypatch, caplog):
    (profile / ".env").write_text("API_SERVER_HOST=0.0.0.0\nAPI_SERVER_KEY=secreto\n", "utf-8")

    def blocked(_env):
        raise PermissionError("API_SERVER_KEY=secreto")

    monkeypatch.setattr("wizard.hermes_config._write_env_file", blocked)
    order = []
    with caplog.at_level("DEBUG"):
        assert _start(monkeypatch, order)["status"] == "success"
    assert order == ["0.0.0.0"]
    assert "PermissionError" in caplog.text and "secreto" not in caplog.text


def test_the_restart_of_a_dead_engine_corrects_it_too(profile, monkeypatch):
    # The supervisor goes straight to the launcher (restart_dead_gateway).
    seen = []
    monkeypatch.setattr(wizard_app, "_ensure_nous_guest_default", _async(lambda: "kept"))
    monkeypatch.setattr(wizard_app, "_ensure_connectors_policy", _async(lambda: "kept"))
    monkeypatch.setattr("wizard.health_check.check_gateway_port", _async(lambda *_a: {"ok": True}))
    monkeypatch.setattr("wizard.health_check.check_gateway_health",
                        _async(lambda *_a: seen.append(read_hermes_dotenv()["API_SERVER_HOST"]) or {"ok": True}))
    (profile / ".env").write_text("API_SERVER_HOST=0.0.0.0\n", "utf-8")
    asyncio.run(wizard_app._start_gateway_impl())
    assert seen == ["127.0.0.1"]


def _async(function):
    async def call(*args, **kwargs):
        return function(*args, **kwargs)
    return call
