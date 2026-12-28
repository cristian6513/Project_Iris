"""A damaged ``config.json`` is kept before IRIS writes over it, and the person is told once.

A half-written or hand-edited file used to be read as empty: IRIS started with its defaults and the
next save replaced the file, losing the settings and the voice keys for good. Now the first read or
write that finds it damaged keeps the same bytes next to it, as ``config-danado-<date>_<time>.json``,
and Core tells it once in the Bandeja. The file can hold keys, so its contents never reach the log.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("IRIS.config")
NOTICE_KIND = "damaged-config"
_COPY = re.compile(r"config-danado-(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-\d{2}(?:-\d+)?\.json")
_lock = threading.Lock()


class DamagedConfig(ValueError):
    """``config.json`` is not a JSON object. Never carries the parser's text, which quotes the file."""


def parse(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise DamagedConfig("config.json is not a JSON object")
    return data


def _read(path: Path) -> bytes:
    """The file's bytes; another program (a sync tool, an antivirus) may hold it for a moment."""
    for attempt in range(3):
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise
        except OSError:
            if attempt == 2:
                raise
            time.sleep(0.05)
    raise AssertionError("unreachable")


def copies(home: Path) -> list[Path]:
    """The kept copies, oldest first."""
    try:
        return sorted(path for path in home.iterdir() if _COPY.fullmatch(path.name) and path.is_file())
    except OSError:
        return []


def _keep(path: Path, raw: bytes) -> None:
    """Keep ``raw`` once; raises OSError when it cannot, so that nobody writes over the original."""
    name = datetime.now().strftime("config-danado-%Y-%m-%d_%H-%M-%S")
    target, extra = path.with_name(f"{name}.json"), 1
    while target.exists():
        extra += 1
        target = path.with_name(f"{name}-{extra}.json")
    fd, temp = tempfile.mkstemp(prefix=".config-danado.", suffix=".tmp", dir=path.parent)  # private to the user
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    logger.warning("config.json was damaged (%d bytes); IRIS kept a copy: %s", len(raw), target.name)


def read_config(path: Path) -> dict[str, Any] | None:
    """The saved settings; None when the file does not exist or was damaged (its copy is kept first).

    Raises OSError when the file cannot be read or its copy cannot be written: then nobody may
    replace it.
    """
    try:
        raw = _read(path)
    except FileNotFoundError:
        return None
    try:
        return parse(raw)
    except DamagedConfig:
        pass
    with _lock:
        if any(kept.stat().st_size == len(raw) and kept.read_bytes() == raw for kept in copies(path.parent)):
            return None
        time.sleep(0.1)  # an editor may be half way through saving it
        try:
            raw = _read(path)
            return parse(raw)
        except FileNotFoundError:
            return None
        except DamagedConfig:
            _keep(path, raw)
            return None


def notice_text(facts: list[dict[str, Any]]) -> tuple[str, str]:
    name = str(facts[-1]["topic"])
    match = _COPY.fullmatch(name)
    when = f" (el {match[1][8:]}/{match[1][5:7]} a las {int(match[2])}:{match[3]})" if match else ""
    return ("Tu configuración estaba dañada", (
        f"IRIS no pudo leer tu archivo de configuración{when} y siguió con los ajustes de fábrica. Antes guardó una "
        f"copia del archivo dañado: «{name}», en la carpeta de datos de IRIS. Abre Configuración y revisa tus "
        "ajustes, sobre todo la voz y sus claves. La copia puede contener tus claves: no la compartas."))


def tell(home: Path) -> None:
    """One Bandeja notice for the copies never told; called by Core when it starts."""
    kept = copies(home)
    if not kept:
        return
    try:
        from core.system_notices import FILE_NAME, SystemNoticeStore

        SystemNoticeStore(home / FILE_NAME).post(
            kind=NOTICE_KIND, facts=[{"key": f"config:{path.name}", "topic": path.name} for path in kept], render=notice_text)
    except Exception as exc:
        logger.warning("The damaged settings notice was not recorded (%s)", type(exc).__name__)
