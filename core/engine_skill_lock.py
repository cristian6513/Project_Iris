"""The AI engine's own lock on the skills IRIS OS manages (2026-12-26).

Every few steps the engine reviews its skills on its own (``agent/background_review.py``) and may
rewrite one it just used. For a skill that came with an app of the Store that was a trap: the
update then found a guide it had not written and refused. The engine already has the answer, a lock
per skill (``locked: true`` in ``<profile>/skills/.usage.json``): ``skill_manage``, ``write_file``,
``patch`` and ``terminal`` refuse to change a locked skill (``tools/skill_lock.py``), while its
owner and IRIS, which write the files themselves, are not affected.

``.usage.json`` is the engine's file, with its counters and the locks its user set. So IRIS:

* takes the engine's own file lock (``.usage.json.lock``, one byte, the same calls) before it reads
  and writes, so neither loses what the other just wrote;
* changes only the ``locked`` field of the skills it names, and writes nothing when they already are;
* never writes over a record it cannot read: with a damaged file the engine refuses every change to
  every skill on its own.

Nothing here raises: a lock that could not be set is tried again later and never stops an install or
the start. Written in-process instead of running the engine's Python because it is checked on every
app action; ``tests/test_engine_skill_lock.py`` proves the pinned engine reads and obeys it.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import tempfile
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("IRIS.skill_lock")

RECORD, RECORD_LOCK = ".usage.json", ".usage.json.lock"
MAX_RECORD_BYTES = 16 * 1024 * 1024
WAIT_S = 3.0  # for the engine to finish its own write
RETRY_AFTER_S = 60.0  # after a failure: the callers run on every app action

_guard = threading.RLock()
# Per skills folder: what the file was when its locked names were last read, and those names.
_seen: dict[str, tuple[tuple[int, int, int], frozenset[str]]] = {}
_failed: dict[str, float] = {}
_warned: set[tuple[str, str]] = set()


class _Unusable(Exception):
    """The record cannot be used now; the text is for the log, without paths."""


def _signature(path: Path) -> tuple[int, int, int] | None:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if not stat.S_ISREG(info.st_mode) or reparse:
        raise _Unusable(f"{path.name} no es un archivo normal")
    if info.st_size > MAX_RECORD_BYTES:
        raise _Unusable(f"{path.name} es demasiado grande")
    return info.st_ino, info.st_mtime_ns, info.st_size


def _read(path: Path) -> dict[str, Any]:
    """The whole record, every key as it is; a missing file is an empty one (as the engine reads it)."""
    if _signature(path) is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, RecursionError):
        raise _Unusable(f"{path.name} está dañado") from None
    if not isinstance(data, dict):
        raise _Unusable(f"{path.name} está dañado")
    return data


def _locked_names(data: dict[str, Any]) -> frozenset[str]:
    return frozenset(name for name, row in data.items() if isinstance(row, dict) and row.get("locked"))


@contextmanager
def _engine_file_lock(folder: Path) -> Iterator[None]:
    """The engine's ``skill_file_lock`` on the same byte of the same file, with a bounded wait."""
    path = folder / RECORD_LOCK
    if not _signature(path) or path.stat().st_size == 0:
        path.write_text(" ", encoding="utf-8")  # Windows locks a byte that exists
    with open(path, "r+", encoding="utf-8") as handle:
        deadline = time.monotonic() + WAIT_S
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise _Unusable("el motor de IA está usando su registro de skills") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_UN)


def _write(path: Path, data: dict[str, Any]) -> None:
    """Atomic, in the engine's own format."""
    text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)
    try:
        content = text.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate the engine escaped: kept as an escape
        content = json.dumps(data, indent=2, sort_keys=True).encode("ascii")
    fd, name = tempfile.mkstemp(prefix=".usage_", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(10):
            try:
                os.replace(name, path)
                return
            except PermissionError:  # Windows: somebody is reading the file at this instant
                if attempt == 9:
                    raise
                time.sleep(0.02)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def _new_row() -> dict[str, Any]:
    """The record the engine creates the first time it sees a skill (``_empty_record``, 1.0.0)."""
    return {"created_by": None, "use_count": 0, "view_count": 0, "last_used_at": None, "last_viewed_at": None,
            "patch_count": 0, "patch_generation": 0, "last_reused_patch_generation": 0, "last_patched_at": None,
            "created_at": datetime.now(timezone.utc).isoformat(), "state": "active", "pinned": False,
            "archived_at": None, "first_seen_at": None}


def _set(folder: Path, names: frozenset[str], locked: bool) -> None:
    path = folder / RECORD
    with _engine_file_lock(folder):
        data = _read(path)
        held = _locked_names(data)
        pending = names - held if locked else names & held
        if pending:
            for name in pending:
                row = data.get(name)
                data[name] = {**(row if isinstance(row, dict) else _new_row()), "locked": locked}
            _write(path, data)
            held = held | pending if locked else held - pending
        signature = _signature(path)
    if signature is not None:
        _seen[str(folder)] = (signature, held)


def set_skill_locks(skills: Path, names: Iterable[str], *, locked: bool = True) -> bool:
    """Lock (or unlock) the skills with these folder names in ``<engine profile>/skills``.

    True when the engine's record says so. False when it could not be read or written: that is
    logged once per reason, tried again after a minute, and never an error for the caller.
    """
    folder, wanted = Path(skills), frozenset(names)
    if not wanted:
        return True
    key = str(folder)
    with _guard:
        try:
            info = os.lstat(folder)
            if not stat.S_ISDIR(info.st_mode):
                raise _Unusable("skills no es una carpeta normal")
            known = _seen.get(key)
            if known is not None and known[0] == _signature(folder / RECORD):
                if (wanted <= known[1]) if locked else not (wanted & known[1]):
                    return True
            if locked and time.monotonic() < _failed.get(key, 0.0):
                return False
            _set(folder, wanted, locked)
            _failed.pop(key, None)
            return True
        except FileNotFoundError:
            return False  # no such profile or no skills yet: nothing to protect
        except (OSError, _Unusable) as exc:
            _failed[key] = time.monotonic() + RETRY_AFTER_S
            reason = str(exc) if isinstance(exc, _Unusable) else (exc.strerror or type(exc).__name__)
            if (key, reason) not in _warned:
                _warned.add((key, reason))
                logger.warning("No se pudieron bloquear las guías de IRIS en el motor de IA (%s); se reintentará.",
                               reason)
            return False


__all__ = ["set_skill_locks"]
