"""IRIS' own notices in the Bandeja (origin «system»): something IRIS changed on its own and tells once.

The first one: IRIS moved a model Google retired to Gemini 3.8 Flash (``core.retired_models``).
A notice is kept until the person reads or dismisses it, like an app notice, but it belongs to IRIS
itself, never to a Store app. It is never shown as a card and never spoken.

Stored in ``<IRIS home>/system_notices.json``: one JSON document, rewritten atomically under a
cross-process lock (the desktop launcher and Core can both write it). Each notice lists the
facts it tells. A change (its ``key``) and what the person reads about it (its ``topic``) are
remembered in ``told`` once told, so neither is told again. News of the same kind joins the notice
of that kind the person has not read yet, so one event is one notice, however many places it touched.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from core.file_lock import interprocess_file_lock

logger = logging.getLogger(__name__)

SCHEMA = "iris.system-notices/v1"
FILE_NAME = "system_notices.json"
LOCK_NAME = ".system_notices.lock"
TITLE_CHARS = 120
TEXT_CHARS = 1000
MAX_NOTICES = 50
MAX_TOLD = 500
_ID = re.compile(r"[0-9a-f]{32}")
_KIND = re.compile(r"[a-z][a-z0-9-]{0,39}")
_ACTIONS = {"read": "read", "unread": "pending", "dismiss": "dismissed", "restore": "pending"}

# Called with no argument after a notice is posted or changed (Core announces the Bandeja).
_listeners: list[Callable[[], None]] = []
_listeners_lock = threading.Lock()


def add_listener(callback: Callable[[], None]) -> None:
    with _listeners_lock:
        if callback not in _listeners:
            _listeners.append(callback)


def remove_listener(callback: Callable[[], None]) -> None:
    with _listeners_lock:
        if callback in _listeners:
            _listeners.remove(callback)


def _changed() -> None:
    with _listeners_lock:
        callbacks = list(_listeners)
    for callback in callbacks:
        try:
            callback()
        except Exception:
            logger.debug("A Bandeja listener failed", exc_info=True)


def _now() -> float:
    return time.time()


class SystemNoticeStore:
    """The notices IRIS keeps for the Bandeja; every method is synchronous (run it in a thread)."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        if self._path is None:
            from core.config import get_iris_home

            self._path = Path(get_iris_home()) / FILE_NAME
        return self._path

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"schema": SCHEMA, "notices": [], "told": []}
        except (OSError, ValueError) as exc:
            # A store that cannot be read is unavailable, never empty: the Bandeja says so.
            raise OSError("system notices unreadable") from exc
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise OSError("system notices: unknown schema")
        notices = [row for row in data.get("notices") or [] if _valid(row)]
        told = [key for key in data.get("told") or [] if isinstance(key, str) and key]
        return {"schema": SCHEMA, "notices": notices, "told": told}

    def _write(self, data: dict[str, Any]) -> None:
        notices = data["notices"]
        if len(notices) > MAX_NOTICES:  # forget the oldest read or dismissed notices first
            done = sorted((row for row in notices if row["inbox_status"] != "pending"),
                          key=lambda row: row["updated_at"])
            drop = {row["id"] for row in done[:len(notices) - MAX_NOTICES]}
            data["notices"] = [row for row in notices if row["id"] not in drop]
        data["told"] = data["told"][-MAX_TOLD:]
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(data, ensure_ascii=False, indent=1))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _locked(self):
        return interprocess_file_lock(self.path.with_name(LOCK_NAME))

    def post(self, *, kind: str, facts: list[dict[str, Any]],
             render: Callable[[list[dict[str, Any]]], tuple[str, str]], now: float | None = None) -> dict[str, Any] | None:
        """Tell the ``facts`` that are news; the notice, or None when none is.

        Each fact has a ``key`` (the change: told once, ever) and a ``topic`` (what the person
        reads, e.g. the old model's name): a change whose topic was already told is recorded
        without a second notice. News joins the unread notice of the same ``kind``, if there is
        one; ``render(facts)`` gives the title and text from all the facts that notice tells.
        """
        if not _KIND.fullmatch(kind) or not all(isinstance(fact.get("key"), str) and fact["key"]
                                                and isinstance(fact.get("topic"), str) for fact in facts):
            raise ValueError("invalid system notice")
        now = _now() if now is None else now
        with self._locked():
            data = self._read()
            told = set(data["told"])
            fresh: dict[str, dict[str, Any]] = {}
            for fact in facts:
                if fact["key"] not in told:
                    fresh.setdefault(fact["key"], fact)
            if not fresh:
                return None
            news: list[dict[str, Any]] = []
            for fact in fresh.values():
                if f"topic:{fact['topic']}" not in told and fact["topic"] not in {item["topic"] for item in news}:
                    news.append(fact)
            data["told"].extend([*fresh, *(f"topic:{fact['topic']}" for fact in news)])
            if not news:
                self._write(data)  # the same news was told already: remember the change, quietly
                return None
            notice = next((row for row in data["notices"] if row["kind"] == kind and row["inbox_status"] == "pending"),
                          None)
            if notice is None:
                notice = {"id": secrets.token_hex(16), "kind": kind, "keys": [], "facts": [], "title": "", "text": "",
                          "inbox_status": "pending", "revision": 0, "created_at": now, "updated_at": now,
                          "read_at": None, "dismissed_at": None}
                data["notices"].append(notice)
            else:
                notice["revision"] += 1
                notice["updated_at"] = max(now, notice["created_at"])
            notice["keys"] = (notice["keys"] + [fact["key"] for fact in news])[-64:]
            notice["facts"] = (notice["facts"] + news)[-64:]
            title, text = render(notice["facts"])
            notice["title"], notice["text"] = str(title)[:TITLE_CHARS] or "Aviso de IRIS", str(text)[:TEXT_CHARS]
            self._write(data)
            result = dict(notice)
        _changed()
        return result

    def inbox_rows(self) -> list[dict[str, Any]]:
        with self._locked():
            return [dict(row) for row in self._read()["notices"]]

    def act(self, notice_id: str, action: str, *, expected_revision: int,
            now: float | None = None) -> tuple[dict[str, Any], bool]:
        """Bandeja actions; a repeated action changes nothing."""
        if not _ID.fullmatch(str(notice_id)):
            raise KeyError(notice_id)
        target = _ACTIONS.get(action)
        if target is None:
            raise ValueError("Acción no admitida en la Bandeja.")
        now = _now() if now is None else now
        with self._locked():
            data = self._read()
            row = next((item for item in data["notices"] if item["id"] == notice_id), None)
            if row is None:
                raise KeyError(notice_id)
            if int(row["revision"]) != int(expected_revision):
                raise ValueError("revision")
            if row["inbox_status"] == target:
                return dict(row), False
            row["inbox_status"] = target
            row["revision"] += 1
            row["updated_at"] = max(now, row["created_at"])
            if target == "read":
                row["read_at"] = now
            if target == "dismissed":
                row["dismissed_at"] = now
            self._write(data)
            return dict(row), True


def _valid(row: Any) -> bool:
    if not isinstance(row, dict):
        return False
    try:
        return bool(
            _ID.fullmatch(row["id"]) and _KIND.fullmatch(row["kind"]) and isinstance(row["title"], str)
            and isinstance(row["text"], str) and row["inbox_status"] in ("pending", "read", "dismissed")
            and isinstance(row["revision"], int) and not isinstance(row["revision"], bool) and row["revision"] >= 0
            and isinstance(row["created_at"], (int, float)) and isinstance(row["updated_at"], (int, float))
            and isinstance(row.get("keys"), list) and isinstance(row.get("facts"), list))
    except (KeyError, TypeError):
        return False
