"""The keys of the hosted voices in ``config.json``, protected by Windows (audit 2026-12-20).

ElevenLabs, MiniMax and Fish Audio keys were plain text in that file. Each one is now saved in
its own field as ``dpapi:v1:<base64>``: only the same Windows user can open it, like the Google
sign-in. In memory ``IRISConfig`` always has the real key, so nothing else changes.

A key is never lost here. What Windows cannot protect stays as plain text (Linux, the container,
a failure), and what it cannot open reads as «no key» while its bytes stay in the file. The log
gets the field and the kind of error, never a value.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
from typing import Any

from core.windows_dpapi import crypt

logger = logging.getLogger("IRIS.config")
FIELDS = ("elevenlabs_api_key", "minimax_api_key", "fish_audio_api_key")
PREFIX = "dpapi:v1:"
AVAILABLE = os.name == "nt"
_told: set[tuple[str, str]] = set()


def _crypt(field: str, data: bytes, *, protect: bool) -> bytes:
    return crypt(data, protect=protect, entropy=b"iris.voice-keys/v1\0" + field.encode("ascii"),
                 description="Iris OS voice key")


def _warn_once(field: str, value: str, what: str, exc: Exception) -> None:
    """Settings are read many times a minute: the same problem is logged once per process."""
    if (field, value) not in _told:
        _told.add((field, value))
        logger.warning("%s %s (%s)", field, what, type(exc).__name__)


def seal(data: dict[str, Any]) -> dict[str, Any]:
    """``data`` as it goes to the file: each plain key protected, once it has been opened again."""
    if not AVAILABLE:
        return data
    sealed = dict(data)
    for field in FIELDS:
        value = data.get(field)
        if not isinstance(value, str) or not value or value.startswith(PREFIX):
            continue
        try:
            plain = value.encode("utf-8")
            blob = _crypt(field, plain, protect=True)
            if _crypt(field, blob, protect=False) != plain:
                raise ValueError("the protected key does not open again")
        except Exception as exc:
            _warn_once(field, "", "was saved without Windows protection", exc)
            continue
        sealed[field] = PREFIX + base64.b64encode(blob).decode("ascii")
    return sealed


def unseal(data: dict[str, Any]) -> dict[str, Any]:
    """``data`` as IRIS uses it. A key that cannot be opened is left out: its default is «no key»."""
    opened = dict(data)
    for field in FIELDS:
        value = data.get(field)
        if not isinstance(value, str) or not value.startswith(PREFIX):
            continue
        try:
            blob = base64.b64decode(value[len(PREFIX):], validate=True)
            opened[field] = _crypt(field, blob, protect=False).decode("utf-8")
        except Exception as exc:
            del opened[field]
            _warn_once(field, value, "cannot be opened by this Windows user; paste it again in Configuración", exc)
    return opened


async def protect_saved(poll_s: float = 5.0) -> None:
    """Protect the keys an earlier version saved as plain text; Core runs it once per start.

    An update still on trial waits: if IRIS goes back to the previous version by itself, that
    version must find the keys as it left them.
    """
    from core import iris_install
    from core.config import protect_saved_voice_keys

    try:
        install = iris_install.find_install()
        while install is not None and not iris_install.read_state(install)["confirmed"]:
            await asyncio.sleep(poll_s)
    except (iris_install.InstallError, OSError) as exc:
        logger.warning("The saved voice keys wait for the next start (%s)", type(exc).__name__)
        return
    await asyncio.to_thread(protect_saved_voice_keys)
