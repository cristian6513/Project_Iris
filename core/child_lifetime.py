"""Helper processes that must not outlive IRIS (Windows).

«Detener» in the installed IRIS, a crash or the Task Manager end Core with ``TerminateProcess``:
none of its clean-up code runs, and Windows leaves its children alive. After using the voice that
left the voice engine behind (about 160 MB) until the PC restarted (found 2026-12-30).

A job object with ``KILL_ON_JOB_CLOSE`` covers every one of those ends: Core holds its only handle,
so Windows itself closes the job, and stops what is inside, the moment Core is gone. What a helper
starts is inside too, except a program it explicitly takes out of the job.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from typing import Any

logger = logging.getLogger("IRIS.children")

_KILL_ON_JOB_CLOSE = 0x2000
_BREAKAWAY_OK = 0x0800
_EXTENDED_LIMITS = 9
_lock = threading.Lock()
_job: int | None = None  # Never closed by hand: it lives exactly as long as this process.


def _kernel32() -> Any:
    import ctypes
    from ctypes import wintypes

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    api.CreateJobObjectW.restype = wintypes.HANDLE
    api.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    api.SetInformationJobObject.restype = wintypes.BOOL
    api.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    api.AssignProcessToJobObject.restype = wintypes.BOOL
    api.CloseHandle.argtypes = (wintypes.HANDLE,)
    api.CloseHandle.restype = wintypes.BOOL
    return api


def _new_job(api: Any) -> int:
    """A job that ends its processes when its last handle closes (the handle is not inheritable)."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
                    ("min_working_set", ctypes.c_size_t), ("max_working_set", ctypes.c_size_t),
                    ("active_processes", wintypes.DWORD), ("affinity", ctypes.c_size_t),
                    ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t),
                    ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

    job = api.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = Extended()
    limits.basic.flags = _KILL_ON_JOB_CLOSE | _BREAKAWAY_OK
    if not api.SetInformationJobObject(job, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)):
        error = ctypes.WinError(ctypes.get_last_error())
        api.CloseHandle(job)
        raise error
    return job


def _windows_handle(process: Any) -> int | None:
    """The handle Python already holds of a process this one started; never looked up by its PID."""
    transport = getattr(process, "_transport", None)  # asyncio.subprocess.Process
    started = transport.get_extra_info("subprocess") if transport is not None else process
    handle = getattr(started, "_handle", None) if isinstance(started, subprocess.Popen) else None
    return int(handle) if handle else None


def end_with_this_process(process: Any) -> bool:
    """Make ``process`` end when this process does, however it ends. False when it could not be
    done: the helper then works as before, and only a normal close stops it."""
    global _job
    if sys.platform != "win32":
        return False
    try:
        handle = _windows_handle(process)
        if handle is None:
            return False
        import ctypes

        api = _kernel32()
        with _lock:
            if _job is None:
                _job = _new_job(api)
        if not api.AssignProcessToJobObject(_job, handle):
            raise ctypes.WinError(ctypes.get_last_error())
        return True
    except (OSError, AttributeError, ValueError) as exc:
        logger.warning("A helper process could not be tied to IRIS: %s", exc)
        return False
