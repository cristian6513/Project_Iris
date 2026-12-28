"""Calendario and Correo from the Nous hosted connectors, beside IRIS' own Google connection.

The person links Google Calendar or Gmail in their Nous account (the tokens live at Nous). IRIS then
reads, only on a click or with «Actualizar automáticamente», through the engine's own connector
client (``nous_connectors_worker.py`` in the engine's Python) and keeps what it read **in memory
only**: nothing of it is written to disk, and closing IRIS forgets it. Only the per-service
preference «Actualizar automáticamente» is saved, plus one yes/no per service: whether a Nous
account was in use, so that after a restart Calendar keeps its reminders and Calendar and Mail ask to
read it again instead of acting as if it was never linked.

Everything here is refused while Permisos blocks «Conectores en la nube» (``connectors.cloud``,
blocked by default): no sign-in, no link, no read, and what was read is dropped. The engine's
``tools.connectors.enabled`` switch, which IRIS writes from the same permission, is a second lock
the worker checks again.

Calendar and Mail get this cache in the shape of the Google owner's cache
(``merge_calendar_caches`` / ``merge_mail_caches``). Both sources may be connected; an account
that is connected both ways (same address) is shown once, from this PC.

«Comprobar» also lists every app linked in the Nous account (Notion, Drive, Slack…), by name and
state only, so Conexiones can show what the AI engine may use there. That list lives in memory too.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)

SCHEMA = "iris.nous-connectors/v1"
PREFS_SCHEMA = "iris.nous-connectors-prefs/v1"
PREFS_FILE = "nous_connectors.json"
CAPABILITY = "connectors.cloud"
SERVICES = ("calendar.read", "gmail.read")
APPS = {"calendar.read": "googlecalendar", "gmail.read": "gmail"}
APP_NAMES = {"calendar.read": "Google Calendar", "gmail.read": "Gmail"}
ACCOUNT_PREFIX = "nacc_"
PORTAL_URL = "https://portal.nousresearch.com/connectors"
# Each app linked in the Nous account: linked, linked but turned off by the account's policy, a
# link not finished yet, or one that no longer works (expired, revoked…).
LINKED_STATES = ("linked", "off", "pending", "lapsed")
MAX_LINKED_APPS = 100
_CONNECTOR = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
PERIOD_SECONDS = 15 * 60
RATE_LIMIT_SECONDS = 30 * 60
CHECK_MIN_SECONDS = 4.0
PENDING_SECONDS = 10 * 60
CALENDAR_PAST_DAYS = 31
CALENDAR_FUTURE_DAYS = 120
MAIL_LIMIT = 100
WORKER_TIMEOUT = 150
MAX_OUTPUT = 8 * 1024 * 1024
# Answers that mean the account is no longer linked: what was read from it is dropped.
UNLINKED_CODES = ("not_connected", "expired", "connectors_off", "not_signed_in", "not_enabled", "sign_in_expired",
                  "not_allowed")

# Plain Spanish for every coded failure the worker or Core can give.
ERRORS = {
    "permission_blocked": "Permisos bloquea «Conectores en la nube». Para usar esta opción, elige Permitir en "
                          "Permisos → Red y servicios.",
    "connectors_off": "Los conectores en la nube están apagados en el motor de IA. Si acabas de permitirlos en "
                      "Permisos, espera unos segundos y pulsa «Comprobar».",
    "not_signed_in": "Inicia sesión con tu cuenta de Nous para usar esta opción.",
    "not_enabled": "Tu cuenta de Nous todavía no tiene los conectores activados. Nous los activa por cuenta; "
                   "revisa tu cuenta en el portal de Nous.",
    "not_connected": "Esta app todavía no está vinculada en tu cuenta de Nous.",
    "expired": "La vinculación con Nous venció. Vuelve a vincular la app.",
    "not_allowed": "Tu cuenta de Nous no permite usar esta app (política de la cuenta o de tu organización).",
    "unsupported_tool": "Nous no ofrece la lectura que IRIS necesita para esta app.",
    "rate_limited": "Nous pidió esperar antes de volver a leer. IRIS lo intentará más tarde.",
    "sign_in_expired": "La sesión de Nous venció. Vuelve a iniciar sesión.",
    "unreachable": "No se pudo hablar con Nous. Revisa tu conexión a internet; se muestra la última lectura.",
    "unrecognized_response": "Nous respondió con datos que IRIS no reconoce. No se mostró nada de esa lectura.",
    "unsupported_runtime": "La versión del motor de IA incluida no ofrece los conectores en la nube.",
    "invalid_request": "La petición no es válida.",
    "provider_error": "Nous no pudo completar la lectura. Vuelve a intentarlo más tarde.",
    "busy": "IRIS ya está hablando con Nous. Espera a que termine.",
    "not_found": "Ese elemento ya no está disponible.",
}


class NousConnectorsError(Exception):
    def __init__(self, code: str):
        super().__init__(ERRORS.get(code, ERRORS["provider_error"]))
        self.code = code if code in ERRORS else "provider_error"


def cloud_connectors_allowed() -> bool:
    """Whether Permisos allows «Conectores en la nube» now; an unreadable policy counts as blocked."""
    try:
        from core.capability_permissions import CapabilityPermissionStore

        for row in CapabilityPermissionStore().snapshot()["capabilities"]:
            if row["id"] == CAPABILITY:
                return row["mode"] == "allow"
    except Exception:
        logger.warning("Permisos could not be read; cloud connectors stay blocked")
    return False


def block_cloud_connectors(store: Any = None) -> bool:
    """Permisos «Conectores en la nube» to Bloquear, written as Permisos writes it (with its audit
    entry): Conexiones' «Dejar de usar en IRIS» stops the AI engine too, not only Correo and
    Calendario. False when it was already blocked (nothing is written then)."""
    from core.capability_permissions import CapabilityPermissionStore

    store = store if store is not None else CapabilityPermissionStore()
    if any(row["id"] == CAPABILITY and row["mode"] == "deny" for row in store.snapshot()["capabilities"]):
        return False
    store.set_mode(CAPABILITY, "deny")
    return True


def nous_signed_in() -> bool:
    """A Nous sign-in is stored in the engine profile (a yes/no; no credential is read here)."""
    try:
        from wizard.hermes_config import has_hermes_auth_profile

        return has_hermes_auth_profile("nous", auth_type="oauth")
    except Exception:
        return False


def app_display_name(connector: str) -> str:
    """A readable name from an app's slug, for when Nous' catalog gave none
    (``todoist_mcp`` → «Todoist», ``googledrive`` → «Google Drive»)."""
    words = [part for part in re.split(r"[_.-]+", connector.removesuffix("_mcp")) if part]
    if words and words[0].startswith("google") and len(words[0]) > len("google"):
        words[0:1] = ["google", words[0][len("google"):]]
    return " ".join(word[:1].upper() + word[1:] for word in words) or connector


def account_id(service: str, key: str) -> str:
    return ACCOUNT_PREFIX + hashlib.sha256(f"{service}\x00{key}".encode()).hexdigest()[:32]


def is_nous_account(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(ACCOUNT_PREFIX) and len(value) == len(ACCOUNT_PREFIX) + 32


def _iso(at: float | None) -> str | None:
    if at is None:
        return None
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


async def _default_invoke(home: Path, request: dict) -> dict:
    from core.mail_classifier_client import worker
    from core.nous_connectors_worker import MARKER

    return await worker(home, request, timeout=WORKER_TIMEOUT, script_name="nous_connectors_worker.py",
                        marker=MARKER, max_output=MAX_OUTPUT)


class NousConnectorsService:
    def __init__(self, home: Path, *, invoke: Callable[[Path, dict], Awaitable[dict]] | None = None,
                 allowed: Callable[[], bool] = cloud_connectors_allowed,
                 signed_in: Callable[[], bool] = nous_signed_in,
                 hermes_home: Path | None = None, clock: Callable[[], float] = time.time,
                 changed: Callable[[], None] | None = None):
        self.home = Path(home)
        self._invoke = invoke or _default_invoke
        self._allowed, self._signed_in = allowed, signed_in
        self._hermes_home, self.clock, self._changed = hermes_home, clock, changed
        self._lock = asyncio.Lock()          # one engine process at a time
        self._read_task: asyncio.Task | None = None
        self._closed = False
        self._status: dict | None = None     # the last «Comprobar» answer
        self._status_at = 0.0
        self._status_error: str | None = None
        self._pending: dict | None = None    # a link the person still has to open
        self._data: dict[str, list[dict]] = {service: [] for service in SERVICES}
        self._sync: dict[str, dict] = {service: {"state": "never"} for service in SERVICES}
        self._next: dict[str, float] = {service: 0.0 for service in SERVICES}
        self._coverage: dict[str, str] | None = None

    # ── Preferences (the only thing saved) ──────────────────────────────

    @property
    def prefs_path(self) -> Path:
        return self.home / PREFS_FILE

    def _saved(self) -> dict:
        try:
            raw = json.loads(self.prefs_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            return {}
        return raw if isinstance(raw, dict) and raw.get("schema") == PREFS_SCHEMA else {}

    def preferences(self) -> dict[str, bool]:
        saved = self._saved().get("auto")
        return {service: isinstance(saved, dict) and saved.get(service) is True for service in SERVICES}

    def in_use(self) -> dict[str, bool]:
        """Per service: a read found at least one Nous account, and no later one said it was unlinked."""
        saved = self._saved().get("in_use")
        return {service: isinstance(saved, dict) and saved.get(service) is True for service in SERVICES}

    def _save_preferences(self, auto: dict[str, bool] | None = None, *, in_use: dict[str, bool] | None = None) -> None:
        auto = self.preferences() if auto is None else auto
        in_use = self.in_use() if in_use is None else in_use
        self.prefs_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"schema": PREFS_SCHEMA, "auto": {key: bool(auto.get(key)) for key in SERVICES},
                              "in_use": {key: bool(in_use.get(key)) for key in SERVICES}},
                             ensure_ascii=False, indent=2)
        handle, temp = tempfile.mkstemp(prefix=f".{PREFS_FILE}.", suffix=".tmp", dir=self.prefs_path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload)
            os.replace(temp, self.prefs_path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    # ── Gate ────────────────────────────────────────────────────────────

    def _forget_data(self) -> None:
        self._data = {service: [] for service in SERVICES}
        self._sync = {service: {"state": "never"} for service in SERVICES}
        self._next = {service: 0.0 for service in SERVICES}
        self._coverage = None
        self._status, self._status_error, self._pending = None, None, None

    def allowed(self) -> bool:
        """Permisos now. A block drops everything read; the next reads start from nothing."""
        try:
            permitted = bool(self._allowed())
        except Exception:
            permitted = False
        if not permitted and (any(self._data.values()) or self._status or self._pending):
            self._forget_data()
            self._notify()
        return permitted

    def _require_allowed(self) -> None:
        if self._closed:
            raise NousConnectorsError("provider_error")
        if not self.allowed():
            raise NousConnectorsError("permission_blocked")

    def _notify(self) -> None:
        if self._changed is not None:
            try:
                self._changed()
            except Exception:
                logger.debug("Nous connectors change listener failed")

    def _engine_home(self) -> Path:
        if self._hermes_home is None:
            from core.vision_model import profile_home

            self._hermes_home = profile_home(None).resolve()
        return self._hermes_home

    async def _call(self, request: dict) -> dict:
        async with self._lock:
            if self._closed:
                raise NousConnectorsError("provider_error")
            answer = await self._invoke(self._engine_home(), request)
        if not isinstance(answer, dict):
            raise NousConnectorsError("provider_error")
        if not answer.get("ok"):
            code = answer.get("code")
            # The process runner's own codes: a timeout or lost answer, an oversized one.
            code = {"request_unknown": "unreachable", "invalid_output": "unrecognized_response"}.get(code, code)
            raise NousConnectorsError(code if code in ERRORS else "provider_error")
        return answer

    # ── Conexiones ──────────────────────────────────────────────────────

    def snapshot(self, local_emails: set[str] | frozenset[str] = frozenset()) -> dict:
        """What Conexiones shows. Never starts the engine or reaches Nous."""
        permitted = self.allowed()
        auto = self.preferences()
        services = {}
        for service in SERVICES:
            app = (self._status or {}).get("apps", {}).get(service) or {}
            accounts = []
            for row in self._data[service]:
                email = (row.get("email") or "").casefold()
                accounts.append({"id": row["id"], "email": row.get("email"), "label": row.get("label"),
                                 "alias": row.get("alias"), "duplicate": bool(email and email in local_emails)})
            sync = dict(self._sync[service])
            if isinstance(sync.get("error"), str):
                sync["error"] = {"code": sync["error"], "message": ERRORS.get(sync["error"], ERRORS["provider_error"])}
            services[service] = {
                "name": APP_NAMES[service], "connector": APPS[service],
                "connected": bool(app.get("connected")) if self._status else None,
                "linked_accounts": [{"alias": item.get("alias"), "label": item.get("label")} for item in app.get("accounts", [])],
                "auto": auto[service], "accounts": accounts, "sync": sync,
            }
        pending = self._pending if self._pending and self._pending["expires_at"] > self.clock() else None
        return {
            "schema": SCHEMA, "permission": {"capability": CAPABILITY, "allowed": permitted},
            "signed_in": self._signed_in() if permitted else None,
            "checked_at": _iso(self._status_at) if self._status else None,
            "state": "ready" if self._status else (self._status_error or "unchecked"),
            "error": ({"code": self._status_error, "message": ERRORS.get(self._status_error, ERRORS["provider_error"])}
                      if self._status_error else None),
            "services": services, "linked_apps": self._linked_view(), "portal_url": PORTAL_URL,
            "pending": ({"service": pending["service"], "url": pending["url"], "expires_at": _iso(pending["expires_at"])}
                        if pending else None),
            "reading": bool(self._read_task and not self._read_task.done()),
        }

    async def check(self, *, force: bool = True) -> None:
        """Ask the engine where the person stands with Nous (signed in, enabled, linked apps)."""
        self._require_allowed()
        if not force and self.clock() - self._status_at < CHECK_MIN_SECONDS:
            return
        try:
            answer = await self._call({"command": "status"})
        except NousConnectorsError as exc:
            self._status, self._status_error, self._status_at = None, exc.code, self.clock()
            self._notify()
            return
        apps = answer.get("apps") if isinstance(answer.get("apps"), dict) else {}
        self._status = {"apps": {service: self._clean_app(apps.get(service)) for service in SERVICES},
                        "linked": self._clean_linked(answer.get("linked"))}
        self._status_error, self._status_at = None, self.clock()
        if self._pending and self._status["apps"].get(self._pending["service"], {}).get("connected"):
            self._pending = None
        self._notify()

    @staticmethod
    def _clean_app(raw: Any) -> dict:
        raw = raw if isinstance(raw, dict) else {}
        accounts = []
        for row in raw.get("accounts") or []:
            if isinstance(row, dict):
                accounts.append({key: (str(row[key])[:200] if isinstance(row.get(key), str) else None)
                                 for key in ("alias", "label", "status")})
        return {"connected": raw.get("connected") is True, "accounts": accounts[:5]}

    @staticmethod
    def _clean_linked(raw: Any) -> list[dict] | None:
        """The apps linked in the Nous account, bounded and named; None when the worker gave no
        list (an older worker, or a list it could not build)."""
        if not isinstance(raw, list):
            return None
        apps, seen = [], set()
        for row in raw[:MAX_LINKED_APPS]:
            if not isinstance(row, dict) or row.get("state") not in LINKED_STATES:
                continue
            connector = row.get("connector")
            if not isinstance(connector, str) or not _CONNECTOR.fullmatch(connector) or connector in seen:
                continue
            seen.add(connector)
            name = row.get("name") if isinstance(row.get("name"), str) else ""
            name = " ".join("".join(c for c in name[:80] if ord(c) >= 32).split()) or app_display_name(connector)
            apps.append({"connector": connector, "name": name, "state": row["state"],
                         "linked": row["state"] in ("linked", "off")})
        return sorted(apps, key=lambda app: (app["name"].casefold(), app["connector"]))

    def _linked_view(self) -> dict:
        """«ready» with the list; «unchecked» before «Comprobar»; «unavailable» when the last check or
        its list failed (Conexiones then shows Gmail and Calendar alone, with a note)."""
        if not self._status:
            return {"state": "unavailable" if self._status_error else "unchecked", "apps": []}
        apps = self._status.get("linked")
        if apps is None:
            return {"state": "unavailable", "apps": []}
        return {"state": "ready", "apps": [dict(app) for app in apps]}

    async def connect(self, service: str) -> dict:
        """Ask Nous for the link that connects one app; the person opens it in the browser."""
        if service not in SERVICES:
            raise NousConnectorsError("invalid_request")
        self._require_allowed()
        answer = await self._call({"command": "connect", "service": service})
        if answer.get("state") == "connected":
            self._pending = None
            await self.check()
            return self.snapshot()
        url = answer.get("url")
        if not isinstance(url, str) or not url.startswith("https://") or len(url) > 2000:
            raise NousConnectorsError("unrecognized_response")
        self._pending = {"service": service, "url": url, "expires_at": self.clock() + PENDING_SECONDS}
        self._notify()
        return self.snapshot()

    def cancel_pending(self) -> None:
        self._pending = None
        self._notify()

    def set_auto(self, services: list[str]) -> dict:
        self._require_allowed()
        if not isinstance(services, list) or any(item not in SERVICES for item in services) or len(set(services)) != len(services):
            raise NousConnectorsError("invalid_request")
        self._save_preferences({service: service in services for service in SERVICES})
        for service in services:
            self._next[service] = 0.0  # turning it on reads at the next pass
        self._notify()
        return self.snapshot()

    def stop_using(self) -> dict:
        """IRIS stops reading Nous and forgets what it read. Accounts stay linked at Nous. The API's
        «Dejar de usar en IRIS» also blocks the permission (``block_cloud_connectors``)."""
        self._save_preferences({}, in_use={})
        self._forget_data()
        self._notify()
        return self.snapshot()

    # ── Reads ───────────────────────────────────────────────────────────

    def request_sync(self, services: list[str] | None = None) -> dict:
        """Start one read in the background (the 202 of Calendar and Mail); never two at once."""
        self._require_allowed()
        wanted = [service for service in (services or SERVICES) if service in SERVICES]
        if not wanted:
            raise NousConnectorsError("invalid_request")
        if self._read_task and not self._read_task.done():
            return {"state": "running", "services": wanted}
        for service in wanted:
            self._sync[service] = {**self._sync[service], "state": "running"}
        self._read_task = asyncio.create_task(self._read(wanted))
        self._notify()
        return {"state": "running", "services": wanted}

    async def sync_now(self, services: list[str] | None = None) -> None:
        """One read, awaited (the periodic pass and tests)."""
        self.request_sync(services)
        task = self._read_task
        if task is not None:
            await asyncio.shield(task)

    def _window(self) -> tuple[str, str]:
        now = datetime.fromtimestamp(self.clock(), timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        start, end = now - timedelta(days=CALENDAR_PAST_DAYS), now + timedelta(days=CALENDAR_FUTURE_DAYS)
        return (start.isoformat().replace("+00:00", "Z"), end.isoformat().replace("+00:00", "Z"))

    async def _read(self, services: list[str]) -> None:
        start, end = self._window()
        try:
            answer = await self._call({"command": "read", "services": services, "start": start, "end": end,
                                       "mail_limit": MAIL_LIMIT})
            results = answer.get("services") if isinstance(answer.get("services"), dict) else {}
        except NousConnectorsError as exc:
            results = {service: {"ok": False, "code": exc.code} for service in services}
        except asyncio.CancelledError:
            for service in services:
                self._sync[service] = {**self._sync[service], "state": "idle" if self._sync[service].get("last_success_at") else "never"}
            raise
        if not self.allowed():
            return  # blocked while reading: nothing of it is kept
        now = self.clock()
        for service in services:
            result = results.get(service) if isinstance(results.get(service), dict) else {"ok": False}
            previous = self._sync[service]
            if result.get("ok"):
                rows = self._accounts(service, result.get("accounts"))
                self._data[service] = rows
                records = sum(len(row.get("events", [])) if service == "calendar.read" else len(row.get("messages", []))
                              for row in rows)
                if service == "calendar.read":
                    self._coverage = {"start": start, "end": end}
                self._mark_in_use(service, bool(rows))
                self._sync[service] = {"state": "idle", "last_success_at": _iso(now), "error": None, "records": records,
                                       "complete": all(row.get("complete", True) for row in rows)}
                self._next[service] = now + PERIOD_SECONDS
            else:
                code = result.get("code") if result.get("code") in ERRORS else "provider_error"
                if code in UNLINKED_CODES:
                    self._data[service] = []  # nothing to show from an account that is no longer linked
                    self._mark_in_use(service, False)
                self._sync[service] = {"state": "error", "last_success_at": previous.get("last_success_at"),
                                       "error": code, "records": previous.get("records", 0)}
                self._next[service] = now + (RATE_LIMIT_SECONDS if code == "rate_limited" else PERIOD_SECONDS)
        self._notify()

    def _mark_in_use(self, service: str, value: bool) -> None:
        current = self.in_use()
        if current[service] != value:
            try:
                self._save_preferences(in_use={**current, service: value})
            except OSError:
                logger.warning("Nous connectors preferences could not be saved")

    def _accounts(self, service: str, raw: Any) -> list[dict]:
        rows = []
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                continue
            row = {"id": account_id(service, item["key"]), "service": service,
                   "email": item.get("email") if isinstance(item.get("email"), str) else None,
                   "label": item.get("label") if isinstance(item.get("label"), str) else None,
                   "alias": item.get("alias") if isinstance(item.get("alias"), str) else None,
                   "complete": item.get("complete") is not False}
            if service == "calendar.read":
                row["calendars"] = [entry for entry in item.get("calendars") or []
                                    if isinstance(entry, dict) and isinstance(entry.get("calendar"), dict)]
                row["events"] = [event for entry in row["calendars"] for event in entry.get("events") or []]
            else:
                row["messages"] = [message for message in item.get("messages") or [] if isinstance(message, dict)]
            rows.append(row)
        return rows

    async def run_periodic(self, *, tick_seconds: float = 60.0) -> None:
        """Reads only what the person set to «Actualizar automáticamente», only while Permisos allows."""
        while not self._closed:
            try:
                await self.periodic_pass()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Nous connectors periodic pass failed; no account data logged")
            await asyncio.sleep(tick_seconds)

    async def periodic_pass(self) -> None:
        if self._closed or not self.allowed():
            return
        auto = self.preferences()
        due = [service for service in SERVICES if auto[service] and self.clock() >= self._next[service]]
        if due and not (self._read_task and not self._read_task.done()):
            await self.sync_now(due)

    async def close(self) -> None:
        self._closed = True
        task = self._read_task
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._forget_data()

    # ── What Calendar and Mail read ─────────────────────────────────────

    def _account_row(self, row: dict, service: str) -> dict:
        auto = self.preferences()[service]
        sync = dict(self._sync[service])
        error = sync.get("error")
        return {"id": row["id"], "email": row.get("email") or "", "label": row.get("label") or row.get("email") or "",
                "auth_state": "connected", "source": "nous",
                "services": {service: {"granted": True, "enabled": auto}},
                "sync": {service: {"state": sync.get("state", "never"), "last_success_at": sync.get("last_success_at"),
                                   "next_attempt_at": _iso(self._next[service]) if auto and self._next[service] else None,
                                   "error": ({"code": error, "message": ERRORS.get(error, "")} if error else None),
                                   "coverage": dict(self._coverage or {}) if service == "calendar.read" else
                                   {"max_messages": MAIL_LIMIT, "complete": bool(sync.get("complete"))}}}}

    def unread(self, service: str) -> bool:
        """A Nous account was in use but nothing is read yet (IRIS just started, or Nous did not answer)."""
        return self.allowed() and not self._data[service] and self.in_use()[service]

    def calendar_pending(self) -> bool:
        """Unread and set to update by itself, so a read comes soon: until then Calendar must not take the
        missing accounts as disconnected (that would withdraw their reminders for good). Without
        «Actualizar automáticamente» it is only said (``unread``): waiting for a click would hold back
        every new reminder, Google's too, since an incomplete view adds none."""
        return self.unread("calendar.read") and self.preferences()["calendar.read"]

    async def calendar_cache(self) -> dict:
        if not self.allowed() or not self._data["calendar.read"]:
            return {"available": False, "accounts": [], "calendars": [], "warnings": [], "coverage": None,
                    "pending": self.calendar_pending(), "unread": self.unread("calendar.read")}
        accounts, calendars = [], []
        for row in self._data["calendar.read"]:
            account = self._account_row(row, "calendar.read")
            accounts.append(account)
            for entry in row["calendars"]:
                calendars.append({"account_id": row["id"], "calendar": entry["calendar"],
                                  "sync": account["sync"]["calendar.read"], "events": list(entry.get("events") or [])})
        return {"available": True, "accounts": accounts, "calendars": calendars, "warnings": [],
                "coverage": dict(self._coverage or {})}

    async def mail_cache(self) -> dict:
        if not self.allowed() or not self._data["gmail.read"]:
            return {"available": False, "accounts": [], "messages": [], "warnings": [],
                    "pending": self.unread("gmail.read")}
        accounts, messages = [], []
        for row in self._data["gmail.read"]:
            accounts.append(self._account_row(row, "gmail.read"))
            messages.extend({"account_id": row["id"], "message": message} for message in row["messages"])
        return {"available": True, "accounts": accounts, "messages": messages, "warnings": []}

    async def mail_body(self, account: str, message_id: str) -> dict:
        """One message's text, asked by a click; never kept."""
        from core.mail_body import BodyError, validate_body

        self._require_allowed()
        row = next((item for item in self._data["gmail.read"] if item["id"] == account), None)
        if row is None or not any(message.get("id") == message_id for message in row["messages"]):
            raise NousConnectorsError("not_found")
        answer = await self._call({"command": "body", "message_id": message_id, "alias": row.get("alias")})
        try:
            return validate_body(answer.get("body"))
        except BodyError:
            raise NousConnectorsError("unrecognized_response") from None


# ── Calendar and Mail: both sources in the Google owner's cache shape ─────────────────────────────

def _live_emails(cache: dict, service: str) -> set[str]:
    emails = set()
    for account in cache.get("accounts", []):
        if (isinstance(account, dict) and account.get("auth_state") in ("connected", "partial")
                and (account.get("services") or {}).get(service, {}).get("granted") is True
                and isinstance(account.get("email"), str) and account["email"]):
            emails.add(account["email"].casefold())
    return emails


def local_emails(google_snapshot: dict | None) -> frozenset[str]:
    """Addresses connected on this PC (any service), for Conexiones' «ya conectada en este PC»."""
    emails = set()
    for account in (google_snapshot or {}).get("accounts", []):
        if (isinstance(account, dict) and account.get("auth_state") in ("connected", "partial")
                and isinstance(account.get("email"), str) and account["email"]):
            emails.add(account["email"].casefold())
    return frozenset(emails)


def _drop_duplicates(google: dict, nous: dict, service: str) -> tuple[list, set[str]]:
    taken = _live_emails(google, service)
    kept, dropped = [], set()
    for account in nous.get("accounts", []):
        email = (account.get("email") or "").casefold()
        if email and email in taken:
            dropped.add(account["id"])  # the same account from this PC wins
        else:
            kept.append(account)
    return kept, dropped


def merge_calendar_caches(google: dict | None, nous: dict | None) -> dict:
    google = google or {"available": False, "accounts": [], "calendars": [], "warnings": []}
    if nous and nous.get("pending"):
        # The account inventory is unknown until the first read: say so, remove nothing.
        return {**google, "nous_pending": True, "nous_unread": True}
    if nous and nous.get("unread"):
        return {**google, "nous_unread": True}
    if not nous or not nous.get("available"):
        return google
    accounts, dropped = _drop_duplicates(google, nous, "calendar.read")
    return {**google, "available": bool(google.get("available")) or bool(accounts),
            "accounts": list(google.get("accounts", [])) + accounts,
            "calendars": list(google.get("calendars", [])) + [row for row in nous.get("calendars", [])
                                                               if row.get("account_id") not in dropped],
            "warnings": list(google.get("warnings", [])) + list(nous.get("warnings", [])),
            "nous_coverage": nous.get("coverage")}


def merge_mail_caches(google: dict | None, nous: dict | None) -> dict:
    google = google or {"available": False, "accounts": [], "messages": [], "warnings": []}
    if nous and nous.get("pending"):
        return {**google, "nous_pending": True}
    if not nous or not nous.get("available"):
        return google
    accounts, dropped = _drop_duplicates(google, nous, "gmail.read")
    return {**google, "available": bool(google.get("available")) or bool(accounts),
            "accounts": list(google.get("accounts", [])) + accounts,
            "messages": list(google.get("messages", [])) + [row for row in nous.get("messages", [])
                                                             if row.get("account_id") not in dropped],
            "warnings": list(google.get("warnings", [])) + list(nous.get("warnings", []))}
