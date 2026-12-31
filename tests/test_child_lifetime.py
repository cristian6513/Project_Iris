"""The voice engine never outlives IRIS, however IRIS ends (core.child_lifetime, 2026-12-31).

After using the voice, «Detener» left the voice engine running (about 160 MB) until the PC restarted:
it ends Core with TerminateProcess, so ``HermesWakeRuntime.close()`` never ran. These tests start real
processes: a stand-in for Core, the helper it ties to itself and a program that helper starts.
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import psutil
import pytest

from core import child_lifetime
from core.hermes_wake import HermesGatewayError, HermesWakeRuntime

ROOT = Path(__file__).resolve().parents[1]
windows = pytest.mark.skipif(sys.platform != "win32", reason="job objects are a Windows feature")

CORE = textwrap.dedent('''
    import asyncio, subprocess, sys
    sys.path.insert(0, sys.argv[1])
    from core.child_lifetime import end_with_this_process
    HELPER = "import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); " \\
             "print(p.pid, flush=True); time.sleep(120)"

    async def main():
        helper = await asyncio.create_subprocess_exec(sys.executable, "-c", HELPER, stdout=subprocess.PIPE)
        tied = sys.argv[2] == "tied" and end_with_this_process(helper)
        started = int(await helper.stdout.readline())
        print(helper.pid, started, tied, flush=True)
        await asyncio.sleep(120)

    asyncio.run(main())
''')


def _gone(processes: list[psutil.Process], seconds: float) -> bool:
    return not psutil.wait_procs(processes, timeout=seconds)[1]


@windows
@pytest.mark.parametrize("mode", ["tied", "loose"])
def test_the_helper_and_what_it_started_end_when_core_is_terminated(mode):
    # The interpreter itself, not the venv's launcher: the launcher adds a process (and a job) of its own.
    core = subprocess.Popen([sys._base_executable, "-c", CORE, str(ROOT), mode], stdout=subprocess.PIPE, text=True)
    family: list[psutil.Process] = []
    try:
        helper, started, tied = core.stdout.readline().split()
        family = [psutil.Process(int(helper)), psutil.Process(int(started))]
        assert tied == str(mode == "tied")
        psutil.Process(core.pid).terminate()  # What core.process_launcher does on «Detener».
        core.wait(10)
        # Without the tie both stay: that is the leftover this fixes.
        assert _gone(family, 10 if mode == "tied" else 1.5) is (mode == "tied")
    finally:
        core.kill()
        for process in family:
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
        core.stdout.close()


@windows
def test_a_tied_helper_still_stops_alone():
    helper = subprocess.Popen([sys._base_executable, "-c", "import time; time.sleep(120)"])
    try:
        assert child_lifetime.end_with_this_process(helper) is True
        job = child_lifetime._job
        assert child_lifetime.end_with_this_process(helper) is True and child_lifetime._job == job  # one job, reused
    finally:
        helper.kill()
        helper.wait(10)


@pytest.mark.parametrize("process", [None, SimpleNamespace(pid=4), SimpleNamespace(
    _transport=SimpleNamespace(get_extra_info=lambda name: SimpleNamespace(_handle=4, pid=4)))])
def test_only_a_process_this_one_started_is_ever_tied(process, monkeypatch):
    # A PID alone could name somebody else's program: nothing is looked up by it.
    monkeypatch.setattr(child_lifetime, "_kernel32", lambda: pytest.fail("no handle of its own, no Windows call"))
    assert child_lifetime.end_with_this_process(process) is False


@windows
def test_a_refusal_of_windows_never_stops_the_voice(monkeypatch, caplog):
    def refuse():
        raise OSError("denied")

    monkeypatch.setattr(child_lifetime, "_kernel32", refuse)
    helper = subprocess.Popen([sys._base_executable, "-c", "import time; time.sleep(120)"])
    try:
        assert child_lifetime.end_with_this_process(helper) is False and helper.poll() is None
    finally:
        helper.kill()
        helper.wait(10)
    assert "could not be tied" in caplog.text


def test_the_voice_engine_is_tied_as_soon_as_it_starts():
    started = SimpleNamespace(returncode=1, pid=0, stdout=None)
    tied = []
    runtime = HermesWakeRuntime()
    with (
        tempfile.TemporaryDirectory() as folder,
        patch("core.hermes_wake.hermes_command_prefix", return_value=["hermes"]),
        patch("core.hermes_wake.get_hermes_repo", return_value=Path(folder)),
        patch("core.hermes_wake.asyncio.create_subprocess_exec", new=AsyncMock(return_value=started)),
        patch("core.hermes_wake.end_with_this_process", side_effect=tied.append),
        patch.object(HermesWakeRuntime, "_drain_server_logs", new=AsyncMock()),
    ):
        with pytest.raises(HermesGatewayError):  # the stand-in has already ended
            asyncio.run(runtime.ensure_gateway())
    assert tied == [started]
