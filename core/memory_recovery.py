"""A damaged ``iris_memory.db`` is kept aside so that IRIS can open, and the person is told once.

A power cut or a full disk can leave the file half written. SQLite then refuses it and IRIS never
started again. Now the damaged file (with its ``-wal`` and ``-shm``) is renamed, as
``iris_memory-danada-<date>_<time>.db``, a new memory begins, and Core tells it in the Bandeja.
Nothing is deleted: the kept file may still hold readable conversations. A folder with the file's
name (a sync tool or a copy gone wrong) stops SQLite just the same and is kept aside too.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("IRIS.memory")
NOTICE_KIND = "damaged-memory"
CHECK_BYTES = 64 * 1024 * 1024  # a larger file is opened without the full check, which would delay the start
_COPY = re.compile(r"iris_memory-danada-(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-\d{2}(?:-\d+)?\.db")
_DAMAGE = {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}


def is_damage(error: BaseException, path: Path | None = None) -> bool:
    """The file itself is broken, or a folder took its place; a locked, read-only or unreachable
    file is not damage."""
    if path is not None and path.is_dir():
        return True
    code = getattr(error, "sqlite_errorcode", None)
    return isinstance(error, sqlite3.DatabaseError) and isinstance(code, int) and (code & 0xFF) in _DAMAGE


def copies(home: Path) -> list[Path]:
    """The kept files, oldest first."""
    try:
        return sorted(path for path in home.iterdir() if _COPY.fullmatch(path.name))
    except OSError:
        return []


def set_aside(path: Path) -> Path:
    """Rename the damaged file and its companions; raises OSError when it cannot, and then nothing is lost."""
    name = datetime.now().strftime("iris_memory-danada-%Y-%m-%d_%H-%M-%S")
    target, extra = path.with_name(f"{name}.db"), 1
    while target.exists():
        extra += 1
        target = path.with_name(f"{name}-{extra}.db")
    path.rename(target)
    for suffix in ("-wal", "-shm"):  # an old journal must never be applied to the new file
        companion = path.with_name(path.name + suffix)
        if companion.exists():
            companion.rename(target.with_name(target.name + suffix))
    logger.warning("iris_memory.db was damaged; IRIS kept it as %s and started a new one", target.name)
    return target


def notice_text(facts: list[dict[str, Any]]) -> tuple[str, str]:
    name = str(facts[-1]["topic"])
    match = _COPY.fullmatch(name)
    when = f" (el {match[1][8:]}/{match[1][5:7]} a las {int(match[2])}:{match[3]})" if match else ""
    return ("Tu historial del chat estaba dañado", (
        f"IRIS no pudo leer el archivo con el historial de tus conversaciones{when} y empezó uno nuevo para poder "
        f"abrir. No borró nada: lo que había sigue en la carpeta de datos de IRIS como «{name}». Tus ajustes y "
        "tus apps siguen igual."))


def tell(home: Path) -> None:
    """One Bandeja notice for the files never told; called by Core when it starts."""
    kept = copies(home)
    if not kept:
        return
    try:
        from core.system_notices import FILE_NAME, SystemNoticeStore

        SystemNoticeStore(home / FILE_NAME).post(
            kind=NOTICE_KIND, facts=[{"key": f"memory:{path.name}", "topic": path.name} for path in kept], render=notice_text)
    except Exception as exc:
        logger.warning("The damaged memory notice was not recorded (%s)", type(exc).__name__)
