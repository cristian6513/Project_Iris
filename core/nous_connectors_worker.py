"""Nous hosted connectors for Calendario and Correo, run by the engine's Python, never IRIS'.

One request on stdin, one marked JSON line on stdout. It uses the engine's own pieces unchanged:
its ``tools.connectors`` switch (IRIS writes it from Permisos), its Nous sign-in, its gateway and
portal clients. Tokens stay at Nous and never pass through here.

Only reads, and only a fixed list of read tools of two connectors (Google Calendar and Gmail):
IRIS never asks the gateway to send, change or delete anything. A tool the portal marks as
anything but «read» is refused even when its name is on the list. What leaves this process is a
bounded projection: no credential, no connection id, no full mail body unless one message is
asked for. «Comprobar» also lists every app linked in the Nous account (name and state only):
the gateway's own list, which ``status`` reads anyway, named from the portal's catalog. No tool
of those apps is run. Loaded by path: Core's package is not on ``sys.path`` here, so only the
standard library and the engine are imported (``mail_body.py`` is loaded beside this file).
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

MARKER = "IRIS_NOUS_CONNECTORS="
APPS = {"calendar.read": "googlecalendar", "gmail.read": "gmail"}
# Preference order inside each group; the first one the gateway offers as «read» is used.
READ_TOOLS: dict[str, dict[str, tuple[str, ...]]] = {
    "googlecalendar": {
        "calendars": ("GOOGLECALENDAR_LIST_CALENDARS",),
        "events": ("GOOGLECALENDAR_EVENTS_LIST", "GOOGLECALENDAR_FIND_EVENT"),
    },
    "gmail": {
        "messages": ("GMAIL_FETCH_EMAILS",),
        "message": ("GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID",),
        "profile": ("GMAIL_GET_PROFILE",),
    },
}
ALLOWED_TOOLS = frozenset(slug for groups in READ_TOOLS.values() for names in groups.values() for slug in names)
INITIATOR = "desktop_page"  # an explicit click in IRIS' Conexiones, never the model
MAX_CALENDARS = 10
CALENDAR_PAGES = 4
CALENDAR_PAGE_SIZE = 250
MAIL_PAGE_SIZE = 50
MAX_MAIL = 200
MAX_ACCOUNTS = 5
MAX_LINKED = 100
_TEXT = 4000
_ALIAS = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_CONNECTOR = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
# The gateway's connection states (engine ``ConnectionStatus``) of a link that no longer works.
_LAPSED = frozenset({"expired", "failed", "revoked", "inactive"})
_SLUG = re.compile(r"^[A-Z][A-Z0-9_]{2,95}$")
_CODES = frozenset({
    "connectors_off", "not_signed_in", "not_enabled", "not_connected", "expired", "not_allowed",
    "unsupported_tool", "rate_limited", "sign_in_expired", "unreachable", "unrecognized_response",
    "unsupported_runtime", "invalid_request", "provider_error",
})


# Failures of the account itself: an optional read (calendar list, profile) stops on them too.
_CONNECTION_CODES = frozenset({"not_connected", "expired", "sign_in_expired", "not_enabled", "connectors_off",
                               "rate_limited", "unreachable"})


class Refusal(Exception):
    """A coded, data-free failure; its code is all that reaches Core."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code if code in _CODES else "provider_error"


# ── Small, bounded projections (shared shapes with core/google_worker.py) ──────────────────────

def _text(value: Any, limit: int = _TEXT) -> str | None:
    if not isinstance(value, str):
        return None
    clean = "".join(c for c in value[:limit] if c in "\n\t" or ord(c) >= 32)
    return clean or None


def _https(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 2000 or not value.startswith("https://"):
        return None
    parts = urlsplit(value)
    return value if parts.hostname and not parts.username and not parts.password else None


def _when(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    result = {key: value[key][:64] for key in ("date", "dateTime", "timeZone") if isinstance(value.get(key), str)}
    return result or None


def event_document(item: Any) -> dict | None:
    """A calendar event as IRIS keeps it. The gateway is asked for single events, so each repeat is
    its own event (its own id): the series link is dropped, IRIS never expands it again."""
    if not isinstance(item, dict) or item.get("status") == "cancelled":
        return None
    identity = _text(item.get("id") or item.get("event_id") or item.get("eventId"), 512)
    start, end = _when(item.get("start")), _when(item.get("end"))
    if not identity or not start or not end:
        return None
    video = None
    for entry in ((item.get("conferenceData") or {}).get("entryPoints") or [])[:20]:
        if isinstance(entry, dict) and entry.get("entryPointType") == "video" and _https(entry.get("uri")):
            video = _https(entry.get("uri"))
            break
    response = next((attendee.get("responseStatus") for attendee in (item.get("attendees") or [])[:500]
                     if isinstance(attendee, dict) and attendee.get("self")), None)
    return {
        "id": identity, "status": _text(item.get("status"), 32), "summary": _text(item.get("summary"), 500),
        "description": _text(item.get("description")), "location": _text(item.get("location"), 500),
        "start": start, "end": end, "updated": _text(item.get("updated"), 64),
        "hangoutLink": _https(item.get("hangoutLink")), "video": video, "htmlLink": _https(item.get("htmlLink")),
        "transparency": _text(item.get("transparency"), 32), "eventType": _text(item.get("eventType"), 64),
        "response": _text(response, 32),
    }


def calendar_document(item: Any) -> dict | None:
    if not isinstance(item, dict):
        return None
    identity = _text(item.get("id"), 512)
    if not identity:
        return None
    return {"id": identity, "summary": _text(item.get("summaryOverride") or item.get("summary"), 500),
            "primary": item.get("primary") is True, "accessRole": _text(item.get("accessRole"), 32),
            "timeZone": _text(item.get("timeZone"), 64), "color": _text(item.get("backgroundColor"), 16),
            "selected": item.get("selected") is True}


def _iso_ms(value: Any) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(int(value)) if 0 <= value <= 253402300799999 else None
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    if value.isdigit():
        return value if int(value) <= 253402300799999 else None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return str(int(parsed.timestamp() * 1000))


def _header_map(item: dict) -> dict[str, str]:
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    found: dict[str, str] = {}
    for header in (payload.get("headers") or [])[:200]:
        if isinstance(header, dict) and isinstance(header.get("name"), str) and isinstance(header.get("value"), str):
            name = header["name"].lower()
            if name in ("subject", "from", "to", "date") and name not in found:
                found[name] = header["value"]
    return found


def message_document(item: Any) -> dict | None:
    """A Gmail message as the cache keeps it (id, labels, date, subject, sender, extract). Both the
    Gmail API shape and the connector's flattened one (messageId, sender, preview…) are read."""
    if not isinstance(item, dict):
        return None
    identity = _text(item.get("id") or item.get("messageId") or item.get("message_id"), 512)
    if not identity or any(ord(c) < 32 for c in identity):
        return None
    headers = _header_map(item)
    preview = item.get("preview") if isinstance(item.get("preview"), dict) else {}
    snippet = item.get("snippet")
    if not isinstance(snippet, str):
        snippet = preview.get("body") if isinstance(preview.get("body"), str) else item.get("messageText")
    if isinstance(snippet, str):
        snippet = " ".join(snippet[:4000].split())[:500]
    labels = item.get("labelIds") if isinstance(item.get("labelIds"), list) else item.get("label_ids")
    labels = [label[:64] for label in (labels or [])[:50] if isinstance(label, str)] if isinstance(labels, list) else []
    date = _iso_ms(item.get("internalDate")) or _iso_ms(item.get("messageTimestamp")) or _iso_ms(item.get("message_timestamp"))
    subject = item.get("subject") if isinstance(item.get("subject"), str) else headers.get("subject") or preview.get("subject")
    sender = item.get("sender") if isinstance(item.get("sender"), str) else headers.get("from")
    to = item.get("to") if isinstance(item.get("to"), str) else headers.get("to")
    return {"id": identity, "threadId": _text(item.get("threadId") or item.get("thread_id"), 512), "labelIds": labels,
            "snippet": _text(snippet, 500) or "", "internalDate": date,
            "headers": {"subject": _text(subject, 1000), "from": _text(sender, 1000), "to": _text(to, 1000),
                        "date": _text(headers.get("date"), 200)}}


def find_list(data: Any, keys: tuple[str, ...], depth: int = 0) -> list | None:
    """The first list under one of ``keys``, looking through wrappers (data, response_data…)."""
    if depth > 4:
        return None
    if isinstance(data, list):
        return data if depth else None
    if not isinstance(data, dict):
        return None
    for key in keys:
        value = data.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            nested = find_list(value, keys, depth + 1)
            if nested is not None:
                return nested
    for value in data.values():
        if isinstance(value, dict):
            nested = find_list(value, keys, depth + 1)
            if nested is not None:
                return nested
    return None


def find_value(data: Any, key: str, depth: int = 0) -> Any:
    if depth > 4 or not isinstance(data, dict):
        return None
    if key in data:
        return data[key]
    for value in data.values():
        found = find_value(value, key, depth + 1)
        if found is not None:
            return found
    return None


def find_dict(data: Any, keys: tuple[str, ...], depth: int = 0) -> dict | None:
    """The first mapping that holds one of ``keys`` (the message inside its wrappers)."""
    if depth > 4 or not isinstance(data, dict):
        return None
    if any(key in data for key in keys):
        return data
    for value in data.values():
        found = find_dict(value, keys, depth + 1)
        if found is not None:
            return found
    return None


def _next_token(data: Any) -> str | None:
    token = find_value(data, "nextPageToken")
    if token is None:
        token = find_value(data, "next_page_token")
    return token if isinstance(token, str) and 0 < len(token) <= 4096 else None


# ── Engine access ──────────────────────────────────────────────────────────────────────────────

class Engine:
    """The engine's connector pieces, behind one seam the tests replace."""

    def config_enabled(self) -> bool:
        from tools.connectors.gateway.config import load_config

        return bool(load_config().enabled)

    def account(self) -> tuple[bool, bool | None]:
        """(signed in to a Nous account, connectors enabled for it by the portal)."""
        from hermes_cli.nous_account import get_nous_portal_account_info

        info = get_nous_portal_account_info()
        if not info.logged_in:
            return False, None
        if getattr(info, "source", None) == "error":
            raise Refusal("unreachable")  # signed in, but the portal could not be asked right now
        return True, getattr(info, "managed_tools", None)

    def available(self) -> bool:
        from tools.connectors.gateway.config import connectors_available

        return bool(connectors_available())

    def client(self):
        from tools.connectors.gateway.client import ConnectorClient

        return ConnectorClient(initiator=INITIATOR)

    def portal(self):
        from tools.connectors.portal.client import PortalConnectorClient

        return PortalConnectorClient()

    @staticmethod
    def planned(app: str, slug: str, arguments: dict):
        from tools.connectors.gateway.merge import PlannedCall

        return PlannedCall(position=0, name=f"connectors__{app}__{slug.removeprefix(app.upper() + '_')}",
                           connector=app, tool=slug, arguments=arguments)


def _gateway_code(exc: BaseException) -> str:
    """The engine's gateway errors, by class name and code, without importing them first."""
    name = type(exc).__name__
    code = str(getattr(exc, "code", "") or "").upper()
    status = getattr(exc, "status", None)
    if isinstance(exc, Refusal):
        return exc.code
    if name == "RateLimited" or status == 429:
        return "rate_limited"
    if name == "GatewayAuthError":
        return "sign_in_expired" if status == 401 or code in {"UNAUTHORIZED", "INVALID_TOKEN", "TOKEN_EXPIRED", "NO_TOKEN"} \
            else "not_enabled"
    if name in {"GatewayUnavailable", "PortalConnectorUnavailable", "PortalToolsUnavailable"}:
        return "not_enabled" if status == 404 else "unreachable"
    if name == "ToolGatewayError":
        return "unreachable" if code in {"TRANSPORT_ERROR", "NO_ORIGIN"} or (status or 0) >= 500 else "provider_error"
    return "provider_error"


def _call_code(error: dict) -> str:
    code = str(error.get("code") or "").upper()
    return {"CONNECTION_REQUIRED": "not_connected", "CONNECTION_EXPIRED": "expired", "TOOL_NOT_ALLOWED": "not_allowed",
            "TOOL_NOT_FOUND": "unsupported_tool", "PROVIDER_RATE_LIMITED": "rate_limited",
            "PROVIDER_TIMEOUT": "unreachable", "POLICY_UNAVAILABLE": "unreachable", "GATEWAY_ERROR": "unreachable",
            "ALIAS_REQUIRED": "not_connected", "ALIAS_UNKNOWN": "not_connected"}.get(code, "provider_error")


def require_ready(engine: Engine) -> None:
    """Fail closed, in the order a person can fix: Permisos, Nous sign-in, the portal's switch."""
    if not engine.config_enabled():
        raise Refusal("connectors_off")
    signed_in, managed = engine.account()
    if not signed_in:
        raise Refusal("not_signed_in")
    if managed is not True or not engine.available():
        raise Refusal("not_enabled")


def _accounts(engine: Engine, app: str) -> list[dict]:
    """The person's live accounts of ``app``: alias, label and status, never the connection id.
    Without the portal's list, one unnamed account is assumed and the gateway picks it."""
    try:
        rows = engine.portal().list_accounts()
    except Exception:
        return [{"key": "default", "alias": None, "label": None, "status": None}]
    accounts = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or str(row.get("connector", "")).lower() != app or row.get("disabled"):
            continue
        alias = row.get("alias") if isinstance(row.get("alias"), str) and _ALIAS.fullmatch(row["alias"]) else None
        identity = str(row.get("connectionId") or alias or row.get("label") or len(accounts))
        accounts.append({"key": hashlib.sha256(identity.encode()).hexdigest()[:24], "alias": alias,
                         "label": _text(row.get("label"), 200), "status": _text(row.get("status"), 16)})
    return accounts[:MAX_ACCOUNTS]


def _field(row: Any, key: str) -> Any:
    return row.get(key) if isinstance(row, dict) else getattr(row, key, None)


def _catalog_names(engine: Engine) -> dict[str, str]:
    """The portal's display name of each app (read only); {} when the catalog cannot be read, and
    Core then names the app from its slug."""
    try:
        rows = _field(engine.portal().catalog(), "connectors")
    except Exception:
        return {}
    names: dict[str, str] = {}
    for row in rows if isinstance(rows, list) else []:
        slug = str(_field(row, "slug") or "").lower()
        name = _text(_field(row, "name"), 80)
        if _CONNECTOR.fullmatch(slug) and name and name.strip():
            names[slug] = " ".join(name.split())
    return names


def linked_apps(engine: Engine, rows: Any) -> list[dict]:
    """Every app linked in the Nous account, or once linked (a lapsed or half-done link stays
    listed, so the person sees it): connector, name and state. An app Nous offers but nobody
    linked is left out. Built from the gateway's list ``status`` already read; only the catalog
    (for the names) is one more read, and only when something is linked."""
    found: dict[str, dict] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        slug = str(row.get("connector") or "").lower()
        if not _CONNECTOR.fullmatch(slug) or slug in found:
            continue
        status = str(row.get("connectionStatus") or row.get("connection_status") or "").lower()
        if row.get("connected") is True:
            state = "off" if row.get("enabled") is False else "linked"
        elif status == "pending":
            state = "pending"
        elif status in _LAPSED:
            state = "lapsed"
        else:
            continue
        found[slug] = {"connector": slug, "name": None, "state": state}
        if len(found) >= MAX_LINKED:
            break
    if found:
        names = _catalog_names(engine)
        for slug, app in found.items():
            app["name"] = names.get(slug)
    return list(found.values())


def status(engine: Engine, _request: dict) -> dict:
    require_ready(engine)
    try:
        rows = engine.client().list_connectors()
    except Exception as exc:
        raise Refusal(_gateway_code(exc)) from None
    apps = {}
    for service, app in APPS.items():
        row = next((item for item in rows or [] if isinstance(item, dict) and str(item.get("connector", "")).lower() == app), None)
        accounts = _accounts(engine, app) if row and row.get("connected") else []
        apps[service] = {"connector": app, "listed": row is not None, "enabled": bool(row and row.get("enabled", True)),
                         "connected": bool(row and row.get("connected")),
                         "connection_status": _text((row or {}).get("connectionStatus") or (row or {}).get("connection_status"), 16),
                         "accounts": [{key: account[key] for key in ("key", "alias", "label", "status")} for account in accounts]}
    try:
        linked = linked_apps(engine, rows)
    except Exception:
        linked = None  # Gmail and Calendar above still answer; Conexiones says the list is missing
    return {"ok": True, "state": "ready", "apps": apps, "linked": linked}


def connect(engine: Engine, request: dict) -> dict:
    """Start linking one app: the gateway answers with a link the person opens in the browser."""
    service = request.get("service")
    if service not in APPS:
        raise Refusal("invalid_request")
    require_ready(engine)
    app = APPS[service]
    try:
        response = engine.client().connections([app])
    except Exception as exc:
        raise Refusal(_gateway_code(exc)) from None
    entry = next((row for row in (response or {}).get("results", []) if isinstance(row, dict)
                  and str(row.get("connector", "")).lower() == app), None)
    if entry is None:
        raise Refusal("unrecognized_response")
    state = entry.get("status")
    if state == "active":
        return {"ok": True, "state": "connected"}
    if state == "initiated":
        url = _https(entry.get("connect_url"))
        if not url:
            raise Refusal("unrecognized_response")
        return {"ok": True, "state": "pending", "url": url}
    reason = str(entry.get("status_reason") or entry.get("instruction") or "").lower()
    raise Refusal("not_allowed" if "policy" in reason or "not allowed" in reason else "provider_error")


class Reader:
    """The read calls of one app, with the gateway's tool list and schemas read once."""

    def __init__(self, engine: Engine, app: str):
        self.engine, self.app = engine, app
        self.client = engine.client()
        self._offered: dict[str, str] | None = None  # slug -> facet, or None when the portal cannot say
        self._schemas: dict[str, dict] = {}

    def offered(self) -> dict[str, str] | None:
        if self._offered is None:
            try:
                listing = self.engine.portal().tools(self.app)
                tools = getattr(listing, "tools", None)
                if tools is None:
                    return None
                self._offered = {str(tool.slug): str(tool.facet) for tool in tools
                                 if not getattr(tool, "deprecated", False)}
            except Exception:
                return None
        return self._offered

    def pick(self, group: str) -> str:
        offered = self.offered()
        for slug in READ_TOOLS[self.app][group]:
            if slug not in ALLOWED_TOOLS or not _SLUG.fullmatch(slug):
                continue
            if offered is None or offered.get(slug) == "read":
                return slug
        raise Refusal("unsupported_tool")

    def properties(self, slug: str) -> dict | None:
        if slug not in self._schemas:
            try:
                answer = self.client.schemas([slug]) or {}
                schema = (answer.get("schemas") or {}).get(slug) or {}
                props = (schema.get("input_schema") or schema.get("inputSchema") or {}).get("properties")
                self._schemas[slug] = props if isinstance(props, dict) else {}
            except Exception:
                self._schemas[slug] = {}
        return self._schemas[slug] or None

    def arguments(self, slug: str, wanted: list[tuple[tuple[str, ...], Any]], alias: str | None) -> dict:
        """Name each argument as the tool's schema does; documented names when it gives none."""
        properties = self.properties(slug)
        arguments: dict[str, Any] = {}
        for names, value in wanted:
            if value is None:
                continue
            name = names[0] if properties is None else next((item for item in names if item in properties), None)
            if name:
                arguments[name] = value
        if alias:
            arguments["connector_alias"] = alias
        return arguments

    def run(self, slug: str, arguments: dict) -> Any:
        if slug not in ALLOWED_TOOLS:
            raise Refusal("unsupported_tool")
        try:
            results = self.client.execute([self.engine.planned(self.app, slug, arguments)])
        except Exception as exc:
            raise Refusal(_gateway_code(exc)) from None
        result = results[0] if isinstance(results, list) and results else None
        if not isinstance(result, dict):
            raise Refusal("unrecognized_response")
        if isinstance(result.get("error"), dict):
            raise Refusal(_call_code(result["error"]))
        return result.get("data")


def _calendar_account(reader: Reader, account: dict, alias: str | None, start: str, end: str) -> dict:
    calendars: list[dict] = []
    try:
        slug = reader.pick("calendars")
        data = reader.run(slug, reader.arguments(slug, [(("max_results", "maxResults"), 50)], alias))
        rows = find_list(data, ("items", "calendars", "calendar_list"))
        calendars = [doc for doc in (calendar_document(row) for row in rows or []) if doc]
    except Refusal as exc:
        if exc.code in _CONNECTION_CODES:
            raise  # the calendar list is optional; a broken connection is not
    chosen = [doc for doc in calendars if doc["primary"]] + [doc for doc in calendars if not doc["primary"] and doc["selected"]]
    if not chosen:
        chosen = [{"id": "primary", "summary": None, "primary": True, "accessRole": None, "timeZone": None,
                   "color": None, "selected": True}]
    email = next((doc["id"] for doc in chosen if doc["primary"] and "@" in doc["id"]), None) or account.get("label")
    slug = reader.pick("events")
    result, complete = [], True
    for calendar in chosen[:MAX_CALENDARS]:
        events, token, seen = [], None, 0
        for _ in range(CALENDAR_PAGES):
            data = reader.run(slug, reader.arguments(slug, [
                (("calendarId", "calendar_id"), calendar["id"]), (("timeMin", "time_min"), start),
                (("timeMax", "time_max"), end), (("singleEvents", "single_events"), True),
                (("orderBy", "order_by"), "startTime"), (("maxResults", "max_results"), CALENDAR_PAGE_SIZE),
                (("pageToken", "page_token"), token)], alias))
            rows = find_list(data, ("items", "events", "event_data"))
            if rows is None:
                if data in (None, {}, []):
                    rows = []
                else:
                    raise Refusal("unrecognized_response")
            seen += len(rows)
            events.extend(doc for doc in (event_document(row) for row in rows) if doc)
            token = _next_token(data)
            if not token:
                break
        else:
            complete = False
        if seen and not events and calendar["id"] != "primary":
            continue  # nothing usable in a secondary calendar is not worth a broken row
        result.append({"calendar": calendar, "events": events})
    return {"key": account["key"], "alias": alias, "label": account.get("label"), "email": _text(email, 320),
            "calendars": result, "complete": complete and len(chosen) <= MAX_CALENDARS}


def _mail_account(reader: Reader, account: dict, alias: str | None, limit: int) -> dict:
    email = account.get("label")
    try:
        slug = reader.pick("profile")
        found = find_value(reader.run(slug, reader.arguments(slug, [(("user_id",), "me")], alias)), "emailAddress")
        email = found if isinstance(found, str) and "@" in found else email
    except Refusal as exc:
        if exc.code in _CONNECTION_CODES:
            raise  # the address is optional; a broken connection is not
    slug = reader.pick("messages")
    messages, token, seen = [], None, 0
    while len(messages) < limit:
        data = reader.run(slug, reader.arguments(slug, [
            (("user_id",), "me"), (("max_results", "maxResults"), min(MAIL_PAGE_SIZE, limit - len(messages))),
            (("verbose",), False), (("include_spam_trash",), False), (("page_token", "pageToken"), token)], alias))
        rows = find_list(data, ("messages", "emails", "items"))
        if rows is None:
            if data in (None, {}, []):
                break
            raise Refusal("unrecognized_response")
        seen += len(rows)
        messages.extend(doc for doc in (message_document(row) for row in rows) if doc)
        token = _next_token(data)
        if not token or not rows:
            break
    if seen and not messages:
        raise Refusal("unrecognized_response")
    return {"key": account["key"], "alias": alias, "label": account.get("label"), "email": _text(email, 320),
            "messages": messages[:limit], "complete": token is None}


def read(engine: Engine, request: dict) -> dict:
    services = request.get("services")
    if not isinstance(services, list) or not services or any(item not in APPS for item in services):
        raise Refusal("invalid_request")
    start, end = request.get("start"), request.get("end")
    limit = request.get("mail_limit", 100)
    if type(limit) is not int or not 1 <= limit <= MAX_MAIL:
        raise Refusal("invalid_request")
    if "calendar.read" in services and any(not isinstance(value, str) or not 10 <= len(value) <= 40
                                           or _iso_ms(value) is None for value in (start, end)):
        raise Refusal("invalid_request")
    require_ready(engine)
    answer: dict[str, Any] = {}
    for service in dict.fromkeys(services):
        app = APPS[service]
        try:
            accounts = _accounts(engine, app)
            if not accounts:
                raise Refusal("not_connected")
            named = len(accounts) > 1
            reader = Reader(engine, app)
            rows = []
            for account in accounts:
                alias = account["alias"] if named else None
                if named and not alias:
                    continue  # several accounts and this one has no name: the gateway cannot pick it
                rows.append(_calendar_account(reader, account, alias, start, end) if service == "calendar.read"
                            else _mail_account(reader, account, alias, limit))
            if not rows:
                raise Refusal("not_connected")
            answer[service] = {"ok": True, "accounts": rows}
        except Refusal as exc:
            answer[service] = {"ok": False, "code": exc.code}
    return {"ok": True, "services": answer}


def _load_mail_body():
    spec = importlib.util.spec_from_file_location("iris_mail_body", Path(__file__).with_name("mail_body.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def body(engine: Engine, request: dict) -> dict:
    message_id, alias = request.get("message_id"), request.get("alias")
    if (not isinstance(message_id, str) or not 0 < len(message_id) <= 512 or any(ord(c) < 32 for c in message_id)
            or (alias is not None and (not isinstance(alias, str) or not _ALIAS.fullmatch(alias)))):
        raise Refusal("invalid_request")
    require_ready(engine)
    reader = Reader(engine, "gmail")
    slug = reader.pick("message")
    data = reader.run(slug, reader.arguments(slug, [(("message_id", "messageId", "id"), message_id),
                                                    (("user_id",), "me"), (("format",), "full")], alias))
    mail = _load_mail_body()
    holder = find_dict(data, ("payload", "messageText", "message_text"))
    if holder is None:
        raise Refusal("unrecognized_response")
    payload = holder.get("payload")
    if isinstance(payload, dict) and payload.get("mimeType"):
        try:
            return {"ok": True, "body": mail.extract_body(payload)}
        except mail.BodyError:
            pass  # the flattened text below, when the connector gives one
    text = holder.get("messageText") if isinstance(holder.get("messageText"), str) else holder.get("message_text")
    if not isinstance(text, str):
        raise Refusal("unrecognized_response")
    text = mail.clean_text(text)
    lossy = len(text) > mail.MAX_BODY_CHARS
    return {"ok": True, "body": mail.validate_body({"schema": mail.SCHEMA, "text": text[:mail.MAX_BODY_CHARS],
                                                    "source_format": "plain" if text.strip() else "empty",
                                                    "lossy": lossy, "attachments_omitted": bool(holder.get("attachmentList"))})}


COMMANDS: dict[str, Callable[[Engine, dict], dict]] = {"status": status, "connect": connect, "read": read, "body": body}


def execute(request: Any, engine: Engine | None = None) -> dict:
    if not isinstance(request, dict) or request.get("command") not in COMMANDS:
        raise Refusal("invalid_request")
    engine = engine or Engine()
    try:
        return COMMANDS[request["command"]](engine, request)
    except Refusal:
        raise
    except (ImportError, AttributeError):
        raise Refusal("unsupported_runtime") from None
    except Exception as exc:
        raise Refusal(_gateway_code(exc)) from None


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        request = json.loads(sys.stdin.read(64001))
        # The engine logs to stdout/stderr; those lines may name accounts, so none leave here.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = execute(request)
    except Refusal as exc:
        result = {"ok": False, "code": exc.code}
    except Exception:
        result = {"ok": False, "code": "provider_error"}
    print(MARKER + json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
