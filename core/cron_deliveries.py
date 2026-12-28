"""Reminders and scheduled tasks: each finished engine run told once by IRIS OS, or kept in the Bandeja.

The engine runs the jobs (``cronjob_manage``). With ``deliver='local'`` it only writes each run's
document to ``<home>/cron/output/<job_id>/<time>.md``; its other targets cannot reach IRIS OS
(Hermes 1.0.0, checked 2026-12-15):

* the API server IRIS OS talks to is request/response only (``supports_async_delivery = False``),
  so ``origin`` from an IRIS chat has no chat to post to (the engine falls back to a messaging home
  channel, if any, or nowhere);
* ``inbox`` files the run into the engine's own Desktop/Web inbox, which IRIS OS does not show;
* an immediate ``run`` re-enters only a chat that can receive pushes.

So the run document on disk is the one durable signal, and Core watches it:

* each document is recorded once, by its path, in ``cron_deliveries.db`` in the IRIS home; a
  restart or a second scan never announces it again. Documents already there when the store is
  created are recorded as seen, so an update never reads old results aloud;
* a result for IRIS OS (the job's ``deliver`` is ``local``, or ``origin`` with no other chat) is
  claimed once (``pending → presenting``); Core tells it when an Iris window is visible on this PC,
  Permisos allows notices and it is still fresh, else it is kept in the Bandeja. A presentation cut
  short by a restart is kept in the Bandeja, never told twice;
* a silent run, and one delivered to another chat (Telegram…), is recorded and never shown.

Methods are synchronous; Core calls them through ``asyncio.to_thread``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.hermes_cron import parse_run_document
from core.response_text import iris_response_envelope

logger = logging.getLogger(__name__)

STORE_NAME = "cron_deliveries.db"
FRESH_S = 10 * 60  # told aloud only this soon after the run; an older result waits in the Bandeja
SPOKEN_CHARS = 600  # a longer result is announced, and read in the Bandeja
TEXT_CHARS = 20_000
NOTE_WINDOW_S = 12 * 3600  # a result is mentioned to the model only in the next half day
NOTE_ROWS = 3
PRUNE_AFTER_S = 7 * 86_400

_ID = re.compile(r"^[0-9a-f]{32}$")
_PROFILE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_JOB = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_EMOTION = re.compile(r"^[a-z_]{1,24}$")
# Where a run's result went: never shown (seen, skipped), waiting (pending), being told
# (presenting), told (delivered) or kept unread in the Bandeja (inbox).
DELIVERIES = ("seen", "skipped", "pending", "presenting", "delivered", "inbox")


def _now() -> float:
    return time.time()


def _clip(text: Any, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


@dataclass(frozen=True)
class RunDocument:
    """One run document found on disk."""

    profile: str
    job_id: str
    file: str
    path: Path
    written_at: float

    @property
    def key(self) -> str:
        return f"{self.profile}:{self.job_id}/{self.file}"

    @property
    def id(self) -> str:
        return hashlib.sha256(self.key.encode("utf-8")).hexdigest()[:32]


def output_roots(hermes_home: Path) -> list[tuple[str, Path]]:
    """The engine's run folders: the default profile's and each named profile's."""
    home = Path(hermes_home)
    roots = [("default", home / "cron" / "output")]
    profiles = home / "profiles"
    try:
        named = sorted(child for child in profiles.iterdir() if child.is_dir()) if profiles.is_dir() else []
    except OSError:
        named = []
    roots.extend((child.name, child / "cron" / "output") for child in named
                 if _PROFILE.fullmatch(child.name) and child.name != "default")
    return roots


def profile_home(hermes_home: Path, profile: str) -> Path:
    home = Path(hermes_home)
    return home if profile == "default" else home / "profiles" / profile


def find_documents(hermes_home: Path) -> list[RunDocument]:
    """Every finished run document; a temporary file mid-write («.output_…») is never one."""
    found: list[RunDocument] = []
    for profile, root in output_roots(hermes_home):
        try:
            if not root.is_dir():
                continue
            for job_dir in root.iterdir():
                if not job_dir.is_dir() or not _JOB.fullmatch(job_dir.name):
                    continue
                for path in job_dir.iterdir():
                    if path.suffix != ".md" or path.name.startswith(".") or not path.is_file():
                        continue
                    found.append(RunDocument(profile, job_dir.name, path.name, path, path.stat().st_mtime))
        except OSError as exc:
            logger.debug("Cron outputs of %s unreadable: %s", profile, exc)
    return found


def read_jobs(home: Path) -> dict[str, dict[str, Any]] | None:
    """The profile's jobs by id; None when the list cannot be read (every job is then unknown)."""
    path = Path(home) / "cron" / "jobs.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    jobs = data.get("jobs", []) if isinstance(data, dict) else data
    return {str(job.get("id")): job for job in jobs if isinstance(job, dict) and job.get("id")} if isinstance(
        jobs, list) else None


def addresses_iris(job: dict[str, Any] | None) -> bool:
    """Whether the job's result is for IRIS OS to tell.

    ``local`` (the right target in IRIS OS), or ``origin`` when the job has no other chat: one
    created in IRIS OS, whose API server cannot receive pushes. An unknown job counts as IRIS OS's,
    so a result is never lost; a job for Telegram or another chat is delivered there by the engine.
    """
    if not isinstance(job, dict):
        return True
    deliver = job.get("deliver")
    raw = deliver if isinstance(deliver, (list, tuple)) else str(deliver or "").split(",")
    parts = [str(part).strip().lower() for part in raw if str(part).strip()] or ["local"]
    if "local" in parts:
        return True
    if "origin" in parts:
        origin = job.get("origin")
        platform = str(origin.get("platform") or "").strip().lower() if isinstance(origin, dict) else ""
        return platform in ("", "api_server")
    return False


def _emotion(text: str) -> str:
    """The IRIS reply's own emotion when the run answered with the avatar contract."""
    try:
        envelope = iris_response_envelope(text) if "{" in text else None
    except Exception:
        envelope = None
    emotion = str((envelope or {}).get("emocion") or "neutral").strip().lower()
    return emotion if _EMOTION.fullmatch(emotion) else "neutral"


def describe(document: RunDocument, jobs: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    """The row to record for a document seen for the first time."""
    try:
        raw = document.path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        raw = ""
    info = parse_run_document(raw)
    job = None if jobs is None else jobs.get(document.job_id)
    name = _clip(info["name"] or (job or {}).get("name") or "Tarea programada", 120)
    delivery, reason = "pending", ""
    if info["outcome"] == "silent":
        delivery, reason = "skipped", "silent"
    elif jobs is not None and not addresses_iris(job):
        delivery, reason = "skipped", "elsewhere"
    return {
        "id": document.id, "output_key": document.key, "profile": document.profile, "job_id": document.job_id,
        "job_name": name, "run_time": _clip(info["run_time"], 40), "written_at": document.written_at,
        "outcome": "failed" if info["outcome"] == "failed" else "completed",
        "text": info["text"][:TEXT_CHARS], "error": info["error"][:600], "emotion": _emotion(raw),
        "delivery": delivery, "reason": reason,
    }


def presentation(row: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """What Iris says for a result, and whether the result itself stays unread in the Bandeja.

    A reminder is said as the run wrote it. A long result, or a failure, is announced in a
    fixed sentence and read in the Bandeja; the engine's error is never spoken.
    """
    name = _clip(row["job_name"], 80)
    if row["outcome"] == "failed":
        text = f"La tarea programada «{name}» no pudo terminar. Te dejé el detalle en la Bandeja."
        return {"texto_hablado": text, "emocion": "neutral", "animacion_virtual": "idle"}, True
    if len(row["text"]) > SPOKEN_CHARS:
        text = f"Terminó la tarea programada «{name}». Te dejé el resultado en la Bandeja."
        return {"texto_hablado": text, "emocion": "neutral", "animacion_virtual": "idle"}, True
    return {"texto_hablado": row["text"], "emocion": row["emotion"] or "neutral", "animacion_virtual": "idle"}, False


def fresh(row: dict[str, Any], now: float) -> bool:
    return now - float(row["written_at"]) <= FRESH_S


def history_note(rows: list[dict[str, Any]]) -> str:
    """Prefixed once to the person's next message, so the model knows what IRIS OS already said.

    The engine's history never sees a result IRIS OS tells by itself (as with background tasks).
    """
    parts = []
    for row in rows[-NOTE_ROWS:]:
        when = time.strftime("%H:%M", time.localtime(float(row["delivered_at"] or row["written_at"])))
        name = _clip(row["job_name"], 80)
        if row["delivery"] == "delivered":
            parts.append(f"a las {when} IRIS OS le dijo al usuario el resultado de la tarea programada "
                         f"«{name}»: «{_clip(row['text'], 240)}»")
        else:
            parts.append(f"a las {when} terminó la tarea programada «{name}» y su resultado quedó en la "
                         "Bandeja de IRIS OS")
    return f"[IRIS OS · aviso, no es un mensaje del usuario: {'; '.join(parts)}.]" if parts else ""


class CronDeliveryStore:
    """One SQLite table: every run document seen, and where its result went."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS cron_deliveries ("
                "id TEXT PRIMARY KEY, output_key TEXT NOT NULL UNIQUE, profile TEXT NOT NULL,"
                "job_id TEXT NOT NULL, job_name TEXT NOT NULL, run_time TEXT NOT NULL DEFAULT '',"
                "written_at REAL NOT NULL, outcome TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',"
                "error TEXT NOT NULL DEFAULT '', emotion TEXT NOT NULL DEFAULT 'neutral',"
                "delivery TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',"
                "inbox_status TEXT NOT NULL DEFAULT 'pending', revision INTEGER NOT NULL DEFAULT 0,"
                "created_at REAL NOT NULL, updated_at REAL NOT NULL, delivered_at REAL, read_at REAL,"
                "dismissed_at REAL, noted INTEGER NOT NULL DEFAULT 0)"
            )
            conn.execute("CREATE TABLE IF NOT EXISTS cron_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def _rows(self, where: str, args: tuple = (), order: str = "written_at") -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            return [dict(row) for row in conn.execute(
                f"SELECT * FROM cron_deliveries WHERE {where} ORDER BY {order}", args)]

    def get(self, row_id: str) -> dict[str, Any] | None:
        found = self._rows("id=?", (row_id,))
        return found[0] if found else None

    def known_keys(self) -> set[str]:
        with closing(self._connect()) as conn:
            return {row[0] for row in conn.execute("SELECT output_key FROM cron_deliveries")}

    def sync(self, hermes_home: Path) -> list[str]:
        """Record the run documents seen for the first time; the ids waiting to be delivered.

        The first sync of a new store records everything as seen: results from before this
        version of IRIS OS are never read aloud or added to the Bandeja.
        """
        documents = find_documents(hermes_home)
        known = self.known_keys()
        new = [document for document in documents if document.key not in known]
        now = _now()
        with closing(self._connect()) as conn, conn:
            baseline = conn.execute("SELECT value FROM cron_meta WHERE key='baseline'").fetchone() is None
            if baseline:
                rows = [{"id": doc.id, "output_key": doc.key, "profile": doc.profile, "job_id": doc.job_id,
                         "job_name": doc.job_id, "written_at": doc.written_at, "outcome": "completed",
                         "delivery": "seen", "reason": "before"} for doc in new]
            else:
                jobs: dict[str, dict[str, dict[str, Any]] | None] = {}
                rows = []
                for doc in new:
                    if doc.profile not in jobs:
                        jobs[doc.profile] = read_jobs(profile_home(hermes_home, doc.profile))
                    rows.append(describe(doc, jobs[doc.profile]))
            for row in rows:
                row.update(created_at=now, updated_at=now)
                names = ",".join(row)
                conn.execute(f"INSERT OR IGNORE INTO cron_deliveries ({names}) VALUES "
                             f"({','.join('?' * len(row))})", tuple(row.values()))
            if baseline:
                conn.execute("INSERT OR REPLACE INTO cron_meta (key, value) VALUES ('baseline', ?)", (str(now),))
        return [row["id"] for row in self._rows("delivery='pending'")]

    def claim(self, row_id: str) -> dict[str, Any] | None:
        """The result, once: pending → presenting. None when someone else has it."""
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                "UPDATE cron_deliveries SET delivery='presenting', updated_at=? WHERE id=? AND delivery='pending'",
                (_now(), row_id))
        return self.get(row_id) if cursor.rowcount == 1 else None

    def settle(self, row_id: str, delivery: str, *, reason: str = "") -> bool:
        """presenting → delivered (Iris said it: read) or inbox (kept unread in the Bandeja)."""
        if delivery not in ("delivered", "inbox"):
            raise ValueError("delivery")
        now = _now()
        status, read_at = ("read", now) if delivery == "delivered" else ("pending", None)
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                "UPDATE cron_deliveries SET delivery=?, reason=?, delivered_at=?, updated_at=?, "
                "revision=revision+1, inbox_status=?, read_at=? WHERE id=? AND delivery='presenting'",
                (delivery, reason, now, now, status, read_at, row_id))
            return cursor.rowcount == 1

    def recover(self) -> int:
        """At start: a presentation a restart cut short may have been heard; kept, never told again."""
        now = _now()
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                "UPDATE cron_deliveries SET delivery='inbox', reason='interrupted', delivered_at=?, "
                "updated_at=?, revision=revision+1, inbox_status='pending' WHERE delivery='presenting'",
                (now, now))
            return cursor.rowcount

    def inbox_rows(self) -> list[dict[str, Any]]:
        """Every told or kept result: the Bandeja is where it can always be read again."""
        return self._rows("delivery IN ('inbox','delivered')")

    def act(self, row_id: str, action: str, *, expected_revision: int) -> tuple[dict[str, Any], bool]:
        """Bandeja actions on a kept result; a repeated action changes nothing."""
        if not _ID.fullmatch(str(row_id)):
            raise KeyError(row_id)
        target = {"read": "read", "unread": "pending", "dismiss": "dismissed", "restore": "pending"}.get(action)
        if target is None:
            raise ValueError("Acción no admitida en la Bandeja.")
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM cron_deliveries WHERE id=? AND delivery IN ('inbox','delivered')",
                               (row_id,)).fetchone()
            if row is None:
                raise KeyError(row_id)
            if int(row["revision"]) != int(expected_revision):
                raise ValueError("revision")
            if row["inbox_status"] == target:
                return dict(row), False
            now = _now()
            conn.execute(
                "UPDATE cron_deliveries SET inbox_status=?, revision=revision+1, updated_at=?, "
                "read_at=CASE WHEN ?='read' THEN ? ELSE read_at END, "
                "dismissed_at=CASE WHEN ?='dismissed' THEN ? ELSE dismissed_at END WHERE id=?",
                (target, now, target, now, target, now, row_id))
        return self.get(row_id), True

    def unnoted(self, now: float | None = None) -> list[dict[str, Any]]:
        """Results told or kept in the last hours that the model has not been told about yet."""
        now = _now() if now is None else now
        return self._rows("delivery IN ('inbox','delivered') AND noted=0 AND delivered_at>=?",
                          (now - NOTE_WINDOW_S,), order="delivered_at")

    def mark_noted(self, row_ids: list[str]) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executemany("UPDATE cron_deliveries SET noted=1 WHERE id=?", [(row_id,) for row_id in row_ids])

    def prune(self, hermes_home: Path, now: float | None = None) -> int:
        """Forget a never-shown document once the engine removed its file (checked one by one)."""
        now = _now() if now is None else now
        roots = dict(output_roots(hermes_home))
        gone = []
        for row in self._rows("delivery IN ('seen','skipped') AND written_at<?", (now - PRUNE_AFTER_S,)):
            root = roots.get(row["profile"])
            name = row["output_key"].partition(":")[2]
            try:
                if root is not None and root.is_dir() and not (root / name).exists():
                    gone.append(row["id"])
            except OSError:
                continue
        with closing(self._connect()) as conn, conn:
            conn.executemany("DELETE FROM cron_deliveries WHERE id=?", [(row_id,) for row_id in gone])
        return len(gone)
