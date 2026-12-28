"""Calendario and Correo from the Nous hosted connectors (core/nous_connectors*.py).

No network and no Nous account: the engine's connector pieces are a fake (``FakeEngine``) and Core's
service gets a scripted worker. Every address and event here is synthetic.
"""
from __future__ import annotations

import asyncio
import base64
import copy
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import nous_connectors_worker as worker
from core.calendar_runtime import CalendarRuntime
from core.calendar_service import CalendarService
from core.mail_service import MailService
from core.nous_connectors import (ACCOUNT_PREFIX, CAPABILITY, MAX_LINKED_APPS, PREFS_FILE, NousConnectorsError,
                                  NousConnectorsService, account_id, app_display_name, block_cloud_connectors,
                                  is_nous_account, merge_calendar_caches, merge_mail_caches)
from core.nous_connectors_api import create_nous_router
from test_calendar_service import ACCOUNT as GOOGLE_ACCOUNT, Cache as GoogleCalendarCache

NOW = datetime(2026, 10, 16, 15, tzinfo=timezone.utc).timestamp()
CAL = worker.READ_TOOLS["googlecalendar"]
MAIL = worker.READ_TOOLS["gmail"]


# ── A fake engine: the gateway and portal clients, scripted ─────────────────────────────────────

class Tool:
    def __init__(self, slug, facet="read"):
        self.slug, self.facet, self.deprecated = slug, facet, False


class Listing:
    def __init__(self, tools):
        self.tools = tools


class GatewayAuthError(Exception):
    def __init__(self, status):
        super().__init__("auth")
        self.status = status


class RateLimited(Exception):
    pass


class FakeClient:
    def __init__(self, engine):
        self.engine = engine

    def list_connectors(self):
        return self.engine.connectors

    def connections(self, apps):
        self.engine.connection_requests.append(apps)
        return self.engine.connection_answer

    def schemas(self, slugs):
        return {"schemas": {slug: self.engine.schemas.get(slug, {}) for slug in slugs}}

    def execute(self, calls):
        call = calls[0]
        self.engine.executed.append(call)
        answer = self.engine.responses[call["slug"]]
        if isinstance(answer, BaseException):
            raise answer
        return [answer(call["arguments"]) if callable(answer) else answer]


class FakePortal:
    def __init__(self, engine):
        self.engine = engine

    def list_accounts(self):
        if isinstance(self.engine.account_rows, BaseException):
            raise self.engine.account_rows
        return self.engine.account_rows

    def tools(self, app):
        if self.engine.tools is None:
            raise RuntimeError("portal down")
        return Listing(self.engine.tools.get(app, []))


class FakeEngine(worker.Engine):
    def __init__(self):
        self.enabled, self.signed, self.managed, self.avail = True, True, True, True
        self.connectors = [{"connector": "googlecalendar", "connected": True, "enabled": True, "connectionStatus": "ACTIVE"},
                           {"connector": "gmail", "connected": False, "enabled": True}]
        self.account_rows = [{"connector": "googlecalendar", "connectionId": "conn-secreto-1", "label": "Personal",
                              "status": "ACTIVE"},
                             {"connector": "gmail", "connectionId": "conn-secreto-2", "label": "Correo", "status": "ACTIVE"}]
        self.tools = {"googlecalendar": [Tool(slug) for group in CAL.values() for slug in group],
                      "gmail": [Tool(slug) for group in MAIL.values() for slug in group]}
        self.schemas = {}
        self.responses = {}
        self.executed = []
        self.connection_requests = []
        self.connection_answer = {"results": []}

    def config_enabled(self):
        return self.enabled

    def account(self):
        return (True, self.managed) if self.signed else (False, None)

    def available(self):
        return self.avail

    def client(self):
        return FakeClient(self)

    def portal(self):
        return FakePortal(self)

    @staticmethod
    def planned(app, slug, arguments):
        return {"app": app, "slug": slug, "arguments": arguments}


def event(identity, start, end, **extra):
    return {"id": identity, "summary": f"Evento {identity}", "status": "confirmed",
            "start": {"dateTime": start, "timeZone": "America/Bogota"},
            "end": {"dateTime": end, "timeZone": "America/Bogota"}, **extra}


def calendar_engine():
    engine = FakeEngine()
    pages = {None: {"data": {"items": [event("uno", "2026-10-16T11:00:00-05:00", "2026-10-16T12:00:00-05:00"),
                                       event("anulado", "2026-10-16T13:00:00-05:00", "2026-10-16T14:00:00-05:00",
                                             status="cancelled")],
                             "nextPageToken": "pagina-2"}},
             "pagina-2": {"data": {"items": [event("dos", "2026-10-17T09:00:00-05:00", "2026-10-17T10:00:00-05:00",
                                                   hangoutLink="https://meet.google.com/qa-nube")]}}}
    engine.responses = {
        "GOOGLECALENDAR_LIST_CALENDARS": {"data": {"calendars": [
            {"id": "ana@example.com", "summary": "Ana", "primary": True, "timeZone": "America/Bogota"},
            {"id": "festivos", "summary": "Festivos", "selected": True},
            {"id": "oculto", "summary": "Oculto", "selected": False}]}},
        "GOOGLECALENDAR_EVENTS_LIST": lambda args: copy.deepcopy(
            pages[args.get("page_token")] if args.get("calendar_id") == "ana@example.com" else {"data": {"items": []}}),
    }
    # The connector's schema names (snake_case) win over the Google API's.
    engine.schemas = {"GOOGLECALENDAR_EVENTS_LIST": {"input_schema": {"properties": {
        key: {} for key in ("calendar_id", "timeMin", "timeMax", "single_events", "order_by", "max_results", "page_token")}}}}
    return engine


READ = {"command": "read", "services": ["calendar.read"], "start": "2026-09-15T00:00:00Z", "end": "2027-02-13T00:00:00Z"}


# ── Worker ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("change,code", [({"enabled": False}, "connectors_off"), ({"signed": False}, "not_signed_in"),
                                         ({"managed": False}, "not_enabled"), ({"managed": None}, "not_enabled"),
                                         ({"avail": False}, "not_enabled")])
def test_worker_fails_closed_in_the_order_a_person_can_fix(change, code):
    engine = FakeEngine()
    for key, value in change.items():
        setattr(engine, key, value)
    with pytest.raises(worker.Refusal) as caught:
        worker.execute({"command": "status"}, engine)
    assert caught.value.code == code and engine.executed == []


def test_status_names_linked_apps_without_any_connection_id():
    result = worker.execute({"command": "status"}, FakeEngine())
    calendar, gmail = result["apps"]["calendar.read"], result["apps"]["gmail.read"]
    assert calendar["connected"] and calendar["accounts"][0]["label"] == "Personal"
    assert not gmail["connected"] and gmail["accounts"] == []
    assert "conn-secreto" not in json.dumps(result)


@pytest.mark.parametrize("answer,expected", [
    ({"connector": "gmail", "status": "initiated", "connect_url": "https://connect.example.test/x"},
     {"ok": True, "state": "pending", "url": "https://connect.example.test/x"}),
    ({"connector": "gmail", "status": "active"}, {"ok": True, "state": "connected"}),
])
def test_connect_returns_the_https_link_or_connected(answer, expected):
    engine = FakeEngine()
    engine.connection_answer = {"results": [answer]}
    assert worker.execute({"command": "connect", "service": "gmail.read"}, engine) == expected
    assert engine.connection_requests == [["gmail"]]


@pytest.mark.parametrize("answer,code", [
    ({"connector": "gmail", "status": "initiated", "connect_url": "http://connect.example.test/x"}, "unrecognized_response"),
    ({"connector": "gmail", "status": "failed", "status_reason": "Blocked by org policy"}, "not_allowed"),
    ({"connector": "otro", "status": "active"}, "unrecognized_response"),
])
def test_connect_refuses_unsafe_or_unknown_answers(answer, code):
    engine = FakeEngine()
    engine.connection_answer = {"results": [answer]}
    with pytest.raises(worker.Refusal) as caught:
        worker.execute({"command": "connect", "service": "gmail.read"}, engine)
    assert caught.value.code == code
    with pytest.raises(worker.Refusal) as caught:
        worker.execute({"command": "connect", "service": "drive.write"}, engine)
    assert caught.value.code == "invalid_request"


def test_calendar_read_uses_only_read_tools_schema_names_and_pages():
    engine = calendar_engine()
    result = worker.execute(READ, engine)
    account, = result["services"]["calendar.read"]["accounts"]
    assert account["email"] == "ana@example.com" and account["complete"] is True
    names = [entry["calendar"]["id"] for entry in account["calendars"]]
    assert names == ["ana@example.com", "festivos"], "primary and selected calendars, never the hidden one"
    events = account["calendars"][0]["events"]
    assert [item["id"] for item in events] == ["uno", "dos"], "cancelled events are dropped, pages followed"
    assert events[1]["hangoutLink"] == "https://meet.google.com/qa-nube"
    assert {call["slug"] for call in engine.executed} <= worker.ALLOWED_TOOLS
    first = next(call for call in engine.executed if call["slug"] == "GOOGLECALENDAR_EVENTS_LIST")
    assert first["arguments"] == {"calendar_id": "ana@example.com", "timeMin": READ["start"], "timeMax": READ["end"],
                                  "single_events": True, "order_by": "startTime", "max_results": 250}
    assert "conn-secreto" not in json.dumps(result)


def test_mail_read_takes_both_the_flat_connector_shape_and_the_gmail_shape():
    engine = FakeEngine()
    engine.connectors[1]["connected"] = True
    engine.responses = {
        "GMAIL_GET_PROFILE": {"data": {"response_data": {"emailAddress": "ana@example.com"}}},
        "GMAIL_FETCH_EMAILS": {"data": {"messages": [
            {"messageId": "m1", "threadId": "t1", "sender": "Equipo <equipo@example.com>", "subject": "Hola",
             "to": "ana@example.com", "messageTimestamp": "2026-10-16T10:00:00Z", "labelIds": ["INBOX", "UNREAD"],
             "preview": {"body": "Texto   de\nprueba"}},
            {"id": "m2", "internalDate": "1792170000000", "snippet": "Otro", "labelIds": ["INBOX"],
             "payload": {"headers": [{"name": "Subject", "value": "Gmail"}, {"name": "From", "value": "x@example.com"}]}},
        ]}},
    }
    result = worker.execute({"command": "read", "services": ["gmail.read"], "mail_limit": 50}, engine)
    account, = result["services"]["gmail.read"]["accounts"]
    first, second = account["messages"]
    assert account["email"] == "ana@example.com"
    assert first == {"id": "m1", "threadId": "t1", "labelIds": ["INBOX", "UNREAD"], "snippet": "Texto de prueba",
                     "internalDate": str(int(datetime(2026, 10, 16, 10, tzinfo=timezone.utc).timestamp() * 1000)),
                     "headers": {"subject": "Hola", "from": "Equipo <equipo@example.com>", "to": "ana@example.com",
                                 "date": None}}
    assert second["headers"]["subject"] == "Gmail" and second["internalDate"] == "1792170000000"
    fetch = next(call for call in engine.executed if call["slug"] == "GMAIL_FETCH_EMAILS")
    assert fetch["arguments"]["verbose"] is False and fetch["arguments"]["include_spam_trash"] is False


def test_a_tool_the_portal_does_not_mark_as_read_is_never_called():
    engine = calendar_engine()
    engine.tools["googlecalendar"] = [Tool("GOOGLECALENDAR_LIST_CALENDARS"), Tool("GOOGLECALENDAR_EVENTS_LIST", "write"),
                                      Tool("GOOGLECALENDAR_FIND_EVENT", "destructive")]
    result = worker.execute(READ, engine)
    assert result["services"]["calendar.read"] == {"ok": False, "code": "unsupported_tool"}
    assert all(call["slug"] != "GOOGLECALENDAR_EVENTS_LIST" for call in engine.executed)


def test_without_the_portal_list_only_the_fixed_read_list_is_used():
    engine = calendar_engine()
    engine.tools = None
    result = worker.execute(READ, engine)
    assert result["services"]["calendar.read"]["ok"] is True
    assert {call["slug"] for call in engine.executed} <= worker.ALLOWED_TOOLS


@pytest.mark.parametrize("failure,code", [
    ({"error": {"code": "CONNECTION_REQUIRED"}}, "not_connected"),
    ({"error": {"code": "CONNECTION_EXPIRED"}}, "expired"),
    ({"error": {"code": "TOOL_NOT_ALLOWED"}}, "not_allowed"),
    ({"error": {"code": "PROVIDER_RATE_LIMITED"}}, "rate_limited"),
    (RateLimited(), "rate_limited"),
    (GatewayAuthError(401), "sign_in_expired"),
    (GatewayAuthError(403), "not_enabled"),
    ({"data": {"unexpected": "shape"}}, "unrecognized_response"),
])
def test_gateway_failures_become_codes(failure, code):
    engine = calendar_engine()
    engine.responses["GOOGLECALENDAR_EVENTS_LIST"] = failure
    result = worker.execute(READ, engine)
    assert result["services"]["calendar.read"] == {"ok": False, "code": code}


def test_a_broken_connection_stops_even_the_optional_calendar_list():
    engine = calendar_engine()
    engine.responses["GOOGLECALENDAR_LIST_CALENDARS"] = {"error": {"code": "CONNECTION_EXPIRED"}}
    assert worker.execute(READ, engine)["services"]["calendar.read"] == {"ok": False, "code": "expired"}
    engine = calendar_engine()
    engine.responses["GOOGLECALENDAR_LIST_CALENDARS"] = {"error": {"code": "TOOL_NOT_FOUND"}}
    account, = worker.execute(READ, engine)["services"]["calendar.read"]["accounts"]
    assert [entry["calendar"]["id"] for entry in account["calendars"]] == ["primary"]


def test_several_accounts_are_read_by_alias_and_an_unnamed_one_is_skipped():
    engine = calendar_engine()
    engine.account_rows = [{"connector": "googlecalendar", "connectionId": "c1", "alias": "trabajo", "label": "Trabajo"},
                           {"connector": "googlecalendar", "connectionId": "c2", "alias": "casa", "label": "Casa"},
                           {"connector": "googlecalendar", "connectionId": "c3", "label": "Sin nombre"}]
    accounts = worker.execute(READ, engine)["services"]["calendar.read"]["accounts"]
    assert [row["alias"] for row in accounts] == ["trabajo", "casa"]
    assert {call["arguments"].get("connector_alias") for call in engine.executed} == {"trabajo", "casa"}
    assert len({row["key"] for row in accounts}) == 2


def test_body_reads_one_message_in_either_shape():
    engine = FakeEngine()
    text = base64.urlsafe_b64encode("Hola Ana".encode()).decode().rstrip("=")
    engine.responses = {"GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID": {"data": {"payload": {"mimeType": "text/plain", "body": {"data": text}}}}}
    assert worker.execute({"command": "body", "message_id": "m1"}, engine)["body"]["text"] == "Hola Ana"
    engine.responses = {"GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID": {"data": {"messageText": "Texto plano", "attachmentList": [{}]}}}
    body = worker.execute({"command": "body", "message_id": "m1", "alias": "casa"}, engine)["body"]
    assert body["text"] == "Texto plano" and body["attachments_omitted"] is True
    assert engine.executed[-1]["arguments"]["connector_alias"] == "casa"
    with pytest.raises(worker.Refusal) as caught:
        worker.execute({"command": "body", "message_id": "m1", "alias": "../otro"}, engine)
    assert caught.value.code == "invalid_request"


def test_an_engine_without_connectors_is_unsupported():
    class Old(FakeEngine):
        def config_enabled(self):
            raise ImportError("no connectors in this engine")

    with pytest.raises(worker.Refusal) as caught:
        worker.execute({"command": "status"}, Old())
    assert caught.value.code == "unsupported_runtime"


def test_the_worker_file_runs_alone_and_answers_one_marked_line(tmp_path):
    script = Path(worker.__file__)
    for request in ({"command": "nada"}, {"command": "read", "services": ["drive.read"]}):
        done = subprocess.run([sys.executable, "-I", "-X", "utf8", str(script)], input=json.dumps(request),
                              capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=tmp_path)
        lines = [line for line in done.stdout.splitlines() if line.startswith(worker.MARKER)]
        assert len(lines) == 1 and json.loads(lines[0][len(worker.MARKER):]) == {"ok": False, "code": "invalid_request"}


# ── Core service ──────────────────────────────────────────────────────────────────────────────────

class Runner:
    """A scripted worker: one answer per command, every request kept."""

    def __init__(self, **answers):
        self.answers = answers
        self.requests = []

    async def __call__(self, home, request):
        self.requests.append(request)
        answer = self.answers.get(request["command"])
        return copy.deepcopy(answer(request) if callable(answer) else answer)


def calendar_read(events=None, email="ana@example.com"):
    events = events if events is not None else [event("uno", "2026-10-16T11:00:00-05:00", "2026-10-16T12:00:00-05:00")]
    return {"ok": True, "services": {"calendar.read": {"ok": True, "accounts": [{
        "key": "k1", "alias": None, "label": "Personal", "email": email, "complete": True,
        "calendars": [{"calendar": {"id": "primary", "summary": "Personal", "primary": True, "timeZone": "America/Bogota"},
                       "events": events}]}]}}}


def mail_read(email="ana@example.com"):
    return {"ok": True, "services": {"gmail.read": {"ok": True, "accounts": [{
        "key": "k2", "alias": None, "label": None, "email": email, "complete": True,
        "messages": [{"id": "m1", "threadId": "t1", "labelIds": ["INBOX", "UNREAD"], "snippet": "Hola",
                      "internalDate": "1792170000000", "headers": {"subject": "Asunto", "from": "x@example.com",
                                                                     "to": email, "date": None}}]}]}}}


def service(tmp_path, runner, *, allowed=True, signed_in=True):
    flag = {"allowed": allowed}
    value = NousConnectorsService(tmp_path, invoke=runner, allowed=lambda: flag["allowed"], signed_in=lambda: signed_in,
                                  hermes_home=tmp_path / "engine", clock=lambda: NOW)
    return value, flag


def both(request):
    answer = {"ok": True, "services": {}}
    if "calendar.read" in request["services"]:
        answer["services"].update(calendar_read()["services"])
    if "gmail.read" in request["services"]:
        answer["services"].update(mail_read()["services"])
    return answer


def test_blocked_by_permisos_nothing_reaches_the_engine(tmp_path):
    runner = Runner(status={"ok": True, "apps": {}}, read=both)
    nous, _ = service(tmp_path, runner, allowed=False)

    async def run():
        for work in (nous.check(), nous.connect("gmail.read"), nous.mail_body(ACCOUNT_PREFIX + "0" * 32, "m1")):
            with pytest.raises(NousConnectorsError) as caught:
                await work
            assert caught.value.code == "permission_blocked"
        for work in (lambda: nous.request_sync(), lambda: nous.set_auto(["calendar.read"])):
            with pytest.raises(NousConnectorsError):
                work()
        await nous.periodic_pass()
        return nous.snapshot(), await nous.calendar_cache(), await nous.mail_cache()

    snap, calendar, mail = asyncio.run(run())
    assert runner.requests == [] and snap["permission"]["allowed"] is False and snap["signed_in"] is None
    assert calendar["available"] is False and mail["available"] is False
    assert not (tmp_path / PREFS_FILE).exists()


def test_check_connect_and_read_keep_data_in_memory_only(tmp_path):
    runner = Runner(status={"ok": True, "apps": {"calendar.read": {"connected": True, "accounts": [{"alias": None, "label": "Personal"}]},
                                                 "gmail.read": {"connected": False}}},
                    connect={"ok": True, "state": "pending", "url": "https://connect.example.test/link"}, read=both)
    nous, _ = service(tmp_path, runner)

    async def run():
        await nous.check()
        snap = await nous.connect("gmail.read")
        await nous.sync_now()
        return snap, nous.snapshot(), await nous.calendar_cache(), await nous.mail_cache()

    pending, snap, calendar, mail = asyncio.run(run())
    assert pending["pending"]["url"] == "https://connect.example.test/link"
    assert snap["services"]["calendar.read"]["connected"] is True and snap["services"]["gmail.read"]["connected"] is False
    account, = calendar["accounts"]
    assert is_nous_account(account["id"]) and account["source"] == "nous" and account["email"] == "ana@example.com"
    assert calendar["calendars"][0]["events"][0]["id"] == "uno"
    assert mail["messages"][0]["message"]["id"] == "m1"
    files = [path.name for path in tmp_path.rglob("*") if path.is_file()]
    assert files == [PREFS_FILE], "only the preferences are saved"
    saved = (tmp_path / PREFS_FILE).read_text(encoding="utf-8")
    assert "ana@example.com" not in saved and "Asunto" not in saved and "uno" not in saved
    assert json.loads(saved)["in_use"] == {"calendar.read": True, "gmail.read": True}


def test_an_unsafe_link_is_refused(tmp_path):
    nous, _ = service(tmp_path, Runner(connect={"ok": True, "state": "pending", "url": "http://connect.example.test/"}))
    with pytest.raises(NousConnectorsError) as caught:
        asyncio.run(nous.connect("gmail.read"))
    assert caught.value.code == "unrecognized_response" and nous.snapshot()["pending"] is None


def test_a_block_after_reading_forgets_what_was_read(tmp_path):
    nous, flag = service(tmp_path, Runner(read=both))
    asyncio.run(nous.sync_now())
    assert asyncio.run(nous.calendar_cache())["available"] is True
    flag["allowed"] = False
    assert asyncio.run(nous.calendar_cache())["available"] is False
    flag["allowed"] = True
    assert asyncio.run(nous.calendar_cache())["accounts"] == [], "nothing comes back without a new read"


def test_errors_keep_or_drop_the_last_read(tmp_path):
    sequence = [both, {"ok": False, "code": "unreachable"},
                {"ok": True, "services": {"calendar.read": {"ok": False, "code": "not_connected"}}},
                {"ok": False, "code": "request_unknown"}]

    def answer(request):
        step = sequence.pop(0)
        return step(request) if callable(step) else step

    runner = Runner(read=answer)
    nous, _ = service(tmp_path, runner)

    async def run():
        await nous.sync_now(["calendar.read"])
        await nous.sync_now(["calendar.read"])  # offline: the last read stays, the error is said
        offline = await nous.calendar_cache(), nous.snapshot()["services"]["calendar.read"]["sync"]
        await nous.sync_now(["calendar.read"])  # unlinked at Nous: nothing is shown from it
        unlinked = await nous.calendar_cache(), nous.in_use()["calendar.read"]
        await nous.sync_now(["calendar.read"])  # a lost worker answer is «unreachable»
        return offline, unlinked, nous.snapshot()["services"]["calendar.read"]["sync"]

    (cache, sync), (after, in_use), lost = asyncio.run(run())
    assert cache["available"] is True and sync["error"]["code"] == "unreachable" and "internet" in sync["error"]["message"]
    assert after["available"] is False and in_use is False
    assert lost["error"]["code"] == "unreachable"


def test_periodic_pass_reads_only_what_updates_by_itself(tmp_path):
    runner = Runner(read=both)
    nous, flag = service(tmp_path, runner)
    asyncio.run(nous.periodic_pass())
    assert runner.requests == [], "nothing is set to update by itself"
    nous.set_auto(["gmail.read"])
    asyncio.run(nous.periodic_pass())
    assert runner.requests[-1]["services"] == ["gmail.read"] and runner.requests[-1]["mail_limit"] == 100
    count = len(runner.requests)
    asyncio.run(nous.periodic_pass())
    assert len(runner.requests) == count, "not again before 15 minutes"
    flag["allowed"] = False
    nous._next["gmail.read"] = 0
    asyncio.run(nous.periodic_pass())
    assert len(runner.requests) == count


def test_after_a_restart_an_account_in_use_is_pending_or_unread(tmp_path):
    first, _ = service(tmp_path, Runner(read=both))
    asyncio.run(first.sync_now())
    manual, _ = service(tmp_path, Runner())
    calendar = asyncio.run(manual.calendar_cache())
    assert calendar["pending"] is False and calendar["unread"] is True, "without auto it is only said"
    assert asyncio.run(manual.mail_cache())["pending"] is True
    manual.set_auto(["calendar.read"])
    assert asyncio.run(manual.calendar_cache())["pending"] is True, "auto: the inventory is unknown until it reads"
    manual.stop_using()
    assert asyncio.run(manual.calendar_cache())["unread"] is False and manual.preferences() == {
        "calendar.read": False, "gmail.read": False}


def test_mail_body_only_for_a_message_that_was_read(tmp_path):
    body = {"schema": "iris.mail-body/v1", "text": "Hola", "source_format": "plain", "lossy": False, "attachments_omitted": False}
    runner = Runner(read=both, body={"ok": True, "body": body})
    nous, _ = service(tmp_path, runner)
    asyncio.run(nous.sync_now(["gmail.read"]))
    account = asyncio.run(nous.mail_cache())["accounts"][0]["id"]
    with pytest.raises(NousConnectorsError) as caught:
        asyncio.run(nous.mail_body(account, "otro"))
    assert caught.value.code == "not_found"
    assert asyncio.run(nous.mail_body(account, "m1"))["text"] == "Hola"
    assert runner.requests[-1] == {"command": "body", "message_id": "m1", "alias": None}


# ── Calendar and Mail with both sources ─────────────────────────────────────────────────────────

def calendar_snapshot(google, nous, start="2026-10-15", end="2026-10-18"):
    return asyncio.run(CalendarService(google, clock=lambda: NOW, nous=nous).snapshot(start, end, "America/Bogota"))


def test_calendar_shows_both_sources_and_the_same_address_once(tmp_path):
    nous, _ = service(tmp_path, Runner(read=lambda request: calendar_read(email="otra@example.com")))
    asyncio.run(nous.sync_now(["calendar.read"]))
    answer = calendar_snapshot(GoogleCalendarCache(), nous)
    sources = {account["id"]: account["source"] for account in answer["accounts"]}
    assert sources[GOOGLE_ACCOUNT] == "google" and list(sources.values()).count("nous") == 1
    assert len(answer["connected_account_ids"]) == 2 and answer["complete"] is True
    assert {item["account_id"] for item in answer["events"]} == set(sources)
    duplicate, _ = service(tmp_path / "dup", Runner(read=lambda request: calendar_read(email="calendar-qa@example.com")))
    asyncio.run(duplicate.sync_now(["calendar.read"]))
    answer = calendar_snapshot(GoogleCalendarCache(), duplicate)
    assert [account["source"] for account in answer["accounts"]] == ["google"], "this PC wins"


def test_pending_nous_accounts_make_the_inventory_unknown_and_unread_only_say_so(tmp_path):
    first, _ = service(tmp_path, Runner(read=both))
    asyncio.run(first.sync_now())
    later, _ = service(tmp_path, Runner())
    unread = calendar_snapshot(GoogleCalendarCache(), later)
    assert unread["nous_unread"] is True and unread["connected_account_ids"] == [GOOGLE_ACCOUNT] and unread["complete"]
    later.set_auto(["calendar.read"])
    pending = calendar_snapshot(GoogleCalendarCache(), later)
    assert any(item["code"] == "nous_pending" for item in pending["warnings"])
    assert pending["connected_account_ids"] is None and pending["calendar_keys"] is None and not pending["complete"]
    alone = calendar_snapshot(None, later)
    assert not any(item["code"] == "client_unavailable" for item in alone["warnings"])


def test_a_window_outside_what_was_read_from_nous_is_said(tmp_path):
    nous, _ = service(tmp_path, Runner(read=both))
    asyncio.run(nous.sync_now(["calendar.read"]))
    far = calendar_snapshot(None, nous, "2027-06-01", "2027-06-30")
    assert any(item["code"] == "nous_window" for item in far["warnings"]) and not far["complete"]


def test_calendar_sync_routes_each_account_to_its_source(tmp_path):
    runner = Runner(read=both)
    nous, _ = service(tmp_path, runner)
    asyncio.run(nous.sync_now(["calendar.read"]))
    google = GoogleCalendarCache()
    nacc = asyncio.run(nous.calendar_cache())["accounts"][0]["id"]

    async def run():
        result = await CalendarService(google, clock=lambda: NOW, nous=nous).sync([GOOGLE_ACCOUNT, nacc])
        await nous._read_task
        return result

    result = asyncio.run(run())
    assert result == {"accepted": True, "account_ids": [GOOGLE_ACCOUNT, nacc], "errors": []}
    assert google.syncs == [(GOOGLE_ACCOUNT, ["calendar.read"])]
    assert runner.requests[-1]["services"] == ["calendar.read"]


def test_actualizar_reads_unread_nous_accounts_even_with_no_other_account(tmp_path):
    first, _ = service(tmp_path, Runner(read=both))
    asyncio.run(first.sync_now())
    runner = Runner(read=both)
    later, _ = service(tmp_path, runner)

    async def run():
        result = await CalendarService(None, clock=lambda: NOW, nous=later).sync(None)
        await later._read_task
        return result

    assert asyncio.run(run()) == {"accepted": True, "account_ids": [], "errors": []}
    assert runner.requests[-1]["services"] == ["calendar.read"]


class GoogleMail:
    def __init__(self):
        self.syncs = []

    async def mail_cache(self):
        return {"available": True, "accounts": [{"id": GOOGLE_ACCOUNT, "email": "pc@example.com", "auth_state": "connected",
                                                 "services": {"gmail.read": {"granted": True, "enabled": False}},
                                                 "sync": {"gmail.read": {"state": "idle", "last_success_at": "2026-10-16T10:00:00Z"}}}],
                "messages": [], "warnings": []}

    async def sync(self, account_id, services):
        self.syncs.append((account_id, services))


def test_mail_projects_routes_bodies_and_reads_unread_nous_accounts(tmp_path):
    body = {"schema": "iris.mail-body/v1", "text": "Hola", "source_format": "plain", "lossy": False, "attachments_omitted": False}
    runner = Runner(read=both, body={"ok": True, "body": body})
    nous, _ = service(tmp_path, runner)
    asyncio.run(nous.sync_now(["gmail.read"]))
    google = GoogleMail()
    page = asyncio.run(MailService(google, nous).snapshot())
    assert {account["source"] for account in page["accounts"]} == {"google", "nous"} and page["nous_pending"] is False
    key = page["messages"][0]["id"]
    assert asyncio.run(MailService(google, nous).body(key))["body"]["text"] == "Hola"
    later, _ = service(tmp_path, Runner(read=both))
    pending = asyncio.run(MailService(None, later).snapshot())
    assert pending["nous_pending"] is True and pending["warnings"][0]["code"] == "nous_pending"

    async def run():
        result = await MailService(None, later).sync([], nous=True)
        await later._read_task
        return result

    assert asyncio.run(run())["accepted"] is True
    with pytest.raises(Exception):
        asyncio.run(MailService(None, later).sync([]))


def test_merges_leave_the_google_cache_alone_without_nous():
    google = {"available": True, "accounts": [], "calendars": [], "warnings": []}
    assert merge_calendar_caches(google, None) is google
    assert merge_calendar_caches(google, {"available": False, "unread": False, "pending": False}) is google
    mail = {"available": True, "accounts": [], "messages": [], "warnings": []}
    assert merge_mail_caches(mail, {"available": False}) is mail


# ── Reminders and the Bandeja ─────────────────────────────────────────────────────────────────────

def test_nous_events_get_reminders_kept_across_a_restart_and_withdrawn_when_unlinked(tmp_path):
    soon = event("cita", "2026-10-16T11:00:00-05:00", "2026-10-16T12:00:00-05:00", hangoutLink="https://meet.google.com/qa-nube")
    home = tmp_path / "profile"
    home.mkdir()
    state = {"nous": None}
    first, _ = service(tmp_path / "nous", Runner(read=lambda request: calendar_read([soon])))
    first.set_auto(["calendar.read"])
    asyncio.run(first.sync_now(["calendar.read"]))
    state["nous"] = first
    google = GoogleCalendarCache()  # an available source makes the account inventory authoritative
    runtime = CalendarRuntime(home, google=lambda: google, clock=lambda: NOW, monotonic=lambda: 100.0, nous=lambda: state["nous"])
    runtime.set_preferences(revision=0, time_zone="America/Bogota", reminders_enabled=True)
    notice, = asyncio.run(runtime.tick(force=True))
    assert notice.account_id.startswith(ACCOUNT_PREFIX) and notice.phase == "before_60"
    assert runtime.public_notice(notice.id)["join_url"] == "https://meet.google.com/qa-nube"
    assert len(runtime.inbox_rows()) == 1

    state["nous"], _ = service(tmp_path / "nous", Runner())  # IRIS restarted: nothing read yet
    asyncio.run(runtime.tick(force=True))
    row, = runtime.inbox_rows()
    assert row.id == notice.id and row.active, "kept until the first read"

    unlinked, _ = service(tmp_path / "nous", Runner(read=lambda request: {"ok": True, "services": {
        "calendar.read": {"ok": False, "code": "not_connected"}}}))
    asyncio.run(unlinked.sync_now(["calendar.read"]))
    state["nous"] = unlinked
    asyncio.run(runtime.tick(force=True))
    assert runtime.inbox_rows() == []
    withdrawn, = runtime.store().inbox_rows(300, include_inactive=True)
    assert withdrawn.id == notice.id and not withdrawn.active
    asyncio.run(runtime.close())


# ── API ───────────────────────────────────────────────────────────────────────────────────────────

class FakeSignIn:
    def __init__(self):
        self.started = []

    async def start(self, provider):
        self.started.append(provider)
        return {"session_id": "sesion-1", "status": "pending", "url": "https://portal.nousresearch.com/device",
                "user_code": "ABCD-1234", "expires_at": "2026-10-16T15:10:00Z", "device_code": "nunca-sale"}

    def get(self, session_id):
        class Session:
            def public(self):
                return {"session_id": session_id, "status": "approved"}
        return Session()

    async def cancel(self, session_id):
        return {"session_id": session_id, "status": "cancelled", "code": "cancelled"}


def api(tmp_path, *, allowed=True, peer="127.0.0.1", block_cloud=None):
    runner = Runner(status={"ok": True, "apps": {}}, read=both)
    nous, flag = service(tmp_path, runner, allowed=allowed)
    sign_in = FakeSignIn()
    app = FastAPI()
    app.include_router(create_nous_router(lambda: nous, sign_in_factory=lambda: sign_in, block_cloud=block_cloud))
    return TestClient(app, client=(peer, 43000), base_url="http://127.0.0.1"), runner, sign_in, flag


def test_api_blocked_reads_state_but_refuses_everything_else(tmp_path):
    browser, runner, sign_in, _ = api(tmp_path, allowed=False)
    state = browser.get("/api/connections/nous")
    assert state.status_code == 200 and state.json()["permission"]["allowed"] is False
    assert state.headers["cache-control"] == "no-store, private"
    for method, path, body in [("post", "/check", None), ("post", "/connect", {"service": "gmail.read"}),
                               ("post", "/sync", {}), ("patch", "/services", {"services": []}), ("post", "/sign-in", None)]:
        answer = getattr(browser, method)("/api/connections/nous" + path, json=body)
        assert answer.status_code == 403 and answer.json()["error"]["code"] == "permission_blocked", path
    assert runner.requests == [] and sign_in.started == []


def test_api_sign_in_exposes_only_the_code_and_the_https_page(tmp_path):
    browser, _, sign_in, _ = api(tmp_path)
    started = browser.post("/api/connections/nous/sign-in").json()
    assert started == {"id": "sesion-1", "status": "pending", "url": "https://portal.nousresearch.com/device",
                       "user_code": "ABCD-1234", "expires_at": "2026-10-16T15:10:00Z"}
    assert sign_in.started == ["nous"]
    assert browser.get("/api/connections/nous/sign-in/sesion-1").json() == {"id": "sesion-1", "status": "approved"}
    cancelled = browser.post("/api/connections/nous/sign-in/sesion-1/cancel").json()
    assert cancelled["status"] == "cancelled" and "cancelado" in cancelled["error"]["message"]


def test_api_check_sync_and_invalid_requests(tmp_path):
    browser, runner, _, _ = api(tmp_path)
    assert browser.post("/api/connections/nous/check").json()["state"] == "ready"
    assert browser.post("/api/connections/nous/sync", json={"services": ["gmail.read"]}).status_code == 202
    assert browser.post("/api/connections/nous/connect", json={"service": "drive.write"}).status_code == 422
    assert browser.patch("/api/connections/nous/services", json={"services": ["x"]}).status_code == 422
    assert {request["command"] for request in runner.requests} >= {"status"}


@pytest.mark.parametrize("peer", ["192.168.1.8", "::ffff:192.168.1.8"])
def test_api_is_for_this_pc_only(tmp_path, peer):
    browser, runner, _, _ = api(tmp_path, peer=peer)
    for method, path in [("get", ""), ("post", "/check"), ("post", "/sign-in")]:
        assert getattr(browser, method)("/api/connections/nous" + path).status_code == 403
    assert runner.requests == []


def test_account_ids_are_opaque_and_stable():
    first = account_id("calendar.read", "k1")
    assert first == account_id("calendar.read", "k1") and first != account_id("gmail.read", "k1")
    assert is_nous_account(first) and not is_nous_account("gacc_" + "a" * 32)


# ── Every app linked in the Nous account (owner's decision of 2026-12-17) ────────────────────────

class CatalogRow:
    """One row of the portal's catalog, typed like the engine's (attributes, not keys)."""

    def __init__(self, slug, name):
        self.slug, self.name = slug, name


class Catalog:
    def __init__(self, rows):
        self.connectors = rows


class CatalogEngine(FakeEngine):
    """The fake engine plus the portal's catalog, counted."""

    def __init__(self, rows, catalog):
        super().__init__()
        self.connectors, self.catalog_answer, self.catalog_calls = rows, catalog, 0

    def portal(self):
        engine = self

        class Portal(FakePortal):
            def catalog(self):
                engine.catalog_calls += 1
                if isinstance(engine.catalog_answer, BaseException):
                    raise engine.catalog_answer
                return engine.catalog_answer

        return Portal(self)


LINKED_ROWS = [
    {"connector": "googlecalendar", "connected": True, "enabled": True, "connectionStatus": "active"},
    {"connector": "gmail", "connected": False, "enabled": True},
    {"connector": "notion", "connected": True, "enabled": True, "connectionStatus": "active", "connectionId": "conn-secreto-3"},
    {"connector": "todoist_mcp", "connected": True, "connectionStatus": "active"},
    {"connector": "slack", "connected": False, "connectionStatus": "expired", "statusReason": "revocado por ana@example.com"},
    {"connector": "canva_mcp", "connected": False, "connectionStatus": "pending"},
    {"connector": "stripe_mcp", "connected": True, "enabled": False, "connectionStatus": "active"},
    {"connector": "asana", "connected": False, "enabled": True},          # offered by Nous, never linked
    {"connector": "../otra", "connected": True},                          # not an app slug
    {"connector": "notion", "connected": False, "connectionStatus": "expired"},  # the same app again
    "no es una fila",
]
CATALOG = Catalog([CatalogRow("googlecalendar", "Google Calendar"), CatalogRow("notion", "  Notion\n"),
                   CatalogRow("canva_mcp", "Canva"), CatalogRow("stripe_mcp", "Stripe"), CatalogRow("slack", "Slack"),
                   CatalogRow("../x", "Mala"), {"slug": "asana", "name": "Asana"}])


def test_status_lists_every_linked_app_by_name_and_state_only():
    engine = CatalogEngine(copy.deepcopy(LINKED_ROWS), CATALOG)
    result = worker.execute({"command": "status"}, engine)
    assert result["linked"] == [
        {"connector": "googlecalendar", "name": "Google Calendar", "state": "linked"},
        {"connector": "notion", "name": "Notion", "state": "linked"},
        {"connector": "todoist_mcp", "name": None, "state": "linked"},
        {"connector": "slack", "name": "Slack", "state": "lapsed"},
        {"connector": "canva_mcp", "name": "Canva", "state": "pending"},
        {"connector": "stripe_mcp", "name": "Stripe", "state": "off"},
    ]
    assert result["apps"]["calendar.read"]["connected"] and not result["apps"]["gmail.read"]["connected"]
    text = json.dumps(result)
    assert "conn-secreto" not in text and "ana@example.com" not in text
    assert engine.catalog_calls == 1 and engine.executed == [], "names only: no tool of any app runs"


def test_without_the_catalog_the_apps_are_listed_unnamed():
    engine = CatalogEngine(copy.deepcopy(LINKED_ROWS), RuntimeError("portal down"))
    result = worker.execute({"command": "status"}, engine)
    assert [app["name"] for app in result["linked"]] == [None] * 6
    assert result["apps"]["calendar.read"]["connected"] is True


def test_nothing_linked_asks_no_catalog():
    engine = CatalogEngine([{"connector": "notion", "connected": False, "enabled": True}], CATALOG)
    assert worker.execute({"command": "status"}, engine)["linked"] == [] and engine.catalog_calls == 0


def test_a_list_that_cannot_be_built_never_breaks_the_check(monkeypatch):
    def broken(engine, rows):
        raise ValueError("forma inesperada")

    monkeypatch.setattr(worker, "linked_apps", broken)
    result = worker.execute({"command": "status"}, FakeEngine())
    assert result["ok"] is True and result["linked"] is None and result["apps"]["calendar.read"]["connected"] is True


def test_the_list_is_bounded():
    rows = [{"connector": f"app{index}", "connected": True} for index in range(worker.MAX_LINKED + 20)]
    assert len(worker.execute({"command": "status"}, CatalogEngine(rows, Catalog([])))["linked"]) == worker.MAX_LINKED


@pytest.mark.parametrize("slug,name", [("todoist_mcp", "Todoist"), ("googledrive", "Google Drive"),
                                       ("googlecalendar", "Google Calendar"), ("gmail", "Gmail"),
                                       ("adobe_marketing_agent_mcp", "Adobe Marketing Agent"), ("google", "Google")])
def test_an_app_without_a_catalog_name_is_named_from_its_slug(slug, name):
    assert app_display_name(slug) == name


def test_check_keeps_the_linked_apps_named_sorted_and_in_memory(tmp_path):
    linked = [
        {"connector": "notion", "name": "Notion", "state": "linked"},
        {"connector": "googledrive", "name": None, "state": "linked"},
        {"connector": "todoist_mcp", "state": "lapsed"},
        {"connector": "canva_mcp", "name": "Canva\u0007 \n Diseño", "state": "pending"},
        {"connector": "stripe_mcp", "name": "Stripe", "state": "off"},
        {"connector": "gmail", "name": "Gmail", "state": "linked"},
        {"connector": "notion", "name": "Otra Notion", "state": "linked"},
        {"connector": "Mal Nombre", "name": "x", "state": "linked"},
        {"connector": "slack", "name": "Slack", "state": "borrada"},
        {"connector": "box", "name": "Box", "state": "linked", "connectionId": "conn-secreto"},
        "texto",
    ]
    nous, _ = service(tmp_path, Runner(status={"ok": True, "apps": {}, "linked": linked}))
    assert nous.snapshot()["linked_apps"] == {"state": "unchecked", "apps": []}
    asyncio.run(nous.check())
    view = nous.snapshot()["linked_apps"]
    assert view["state"] == "ready"
    assert [(app["name"], app["state"], app["linked"]) for app in view["apps"]] == [
        ("Box", "linked", True), ("Canva Diseño", "pending", False), ("Gmail", "linked", True),
        ("Google Drive", "linked", True), ("Notion", "linked", True), ("Stripe", "off", True),
        ("Todoist", "lapsed", False)]
    assert all(set(app) == {"connector", "name", "state", "linked"} for app in view["apps"])
    assert "conn-secreto" not in json.dumps(nous.snapshot())
    assert not any(path.is_file() for path in tmp_path.rglob("*")), "the list is never saved"


def test_core_bounds_the_list_too(tmp_path):
    linked = [{"connector": f"app{index}", "name": f"App {index:03d}", "state": "linked"} for index in range(MAX_LINKED_APPS + 5)]
    nous, _ = service(tmp_path, Runner(status={"ok": True, "apps": {}, "linked": linked}))
    asyncio.run(nous.check())
    assert len(nous.snapshot()["linked_apps"]["apps"]) == MAX_LINKED_APPS


@pytest.mark.parametrize("linked", ["absent", None, "texto", {"notion": "linked"}])
def test_without_a_list_the_check_still_shows_gmail_and_calendar(tmp_path, linked):
    answer = {"ok": True, "apps": {"gmail.read": {"connected": True}}}
    if linked != "absent":
        answer["linked"] = linked
    nous, _ = service(tmp_path, Runner(status=answer))
    asyncio.run(nous.check())
    snap = nous.snapshot()
    assert snap["state"] == "ready" and snap["services"]["gmail.read"]["connected"] is True
    assert snap["linked_apps"] == {"state": "unavailable", "apps": []}


def test_a_failed_check_a_block_or_stopping_drops_the_list(tmp_path):
    ready = {"ok": True, "apps": {}, "linked": [{"connector": "notion", "name": "Notion", "state": "linked"}]}
    answers = iter([ready, {"ok": False, "code": "unreachable"}, ready, ready])
    nous, flag = service(tmp_path, Runner(status=lambda request: next(answers)))
    asyncio.run(nous.check())
    assert [app["name"] for app in nous.snapshot()["linked_apps"]["apps"]] == ["Notion"]
    asyncio.run(nous.check())
    snap = nous.snapshot()
    assert snap["error"]["code"] == "unreachable" and snap["linked_apps"] == {"state": "unavailable", "apps": []}
    asyncio.run(nous.check())
    flag["allowed"] = False
    assert nous.snapshot()["linked_apps"] == {"state": "unchecked", "apps": []}
    flag["allowed"] = True
    asyncio.run(nous.check())
    assert nous.stop_using()["linked_apps"] == {"state": "unchecked", "apps": []}


def test_api_state_carries_the_linked_apps(tmp_path):
    browser, runner, _, _ = api(tmp_path)
    runner.answers["status"] = {"ok": True, "apps": {}, "linked": [{"connector": "notion", "name": "Notion", "state": "linked"}]}
    assert browser.get("/api/connections/nous").json()["linked_apps"] == {"state": "unchecked", "apps": []}
    checked = browser.post("/api/connections/nous/check").json()
    assert checked["linked_apps"] == {"state": "ready", "apps": [
        {"connector": "notion", "name": "Notion", "state": "linked", "linked": True}]}


# ── «Dejar de usar en IRIS» also blocks «Conectores en la nube» (owner's decision of 2026-12-17) ──

def policy_store(tmp_path, mode):
    """A Permisos ledger of its own (never the real profile), with «Conectores en la nube» at ``mode``."""
    from core.capability_permissions import CapabilityPermissionStore

    store = CapabilityPermissionStore(tmp_path / "permisos" / "capability_permissions.json")
    if mode != "deny":
        store.set_mode(CAPABILITY, mode)
    return store


def cloud_mode(store):
    return next(row["mode"] for row in store.snapshot()["capabilities"] if row["id"] == CAPABILITY)


def test_block_cloud_connectors_writes_bloquear_like_permisos_once(tmp_path):
    store = policy_store(tmp_path, "allow")
    assert cloud_mode(store) == "allow"
    assert block_cloud_connectors(store) is True
    assert cloud_mode(store) == "deny"
    entry = store.snapshot()["audit"][0]
    assert (entry["kind"], entry["capability"], entry["verdict"], entry["detail"]) == (
        "policy_changed", CAPABILITY, "deny", "allow -> deny")
    audit = len(store.snapshot()["audit"])
    assert block_cloud_connectors(store) is False, "already blocked: nothing is written"
    assert len(store.snapshot()["audit"]) == audit


def test_api_stop_needs_the_dialogs_confirmation(tmp_path):
    calls = []

    async def block():
        calls.append("block")
        return {"changed": True, "engine": "Aplicado en el motor de IA."}

    browser, runner, _, _ = api(tmp_path, block_cloud=block)
    runner.answers["status"] = {"ok": True, "apps": {}, "linked": [{"connector": "notion", "name": "Notion", "state": "linked"}]}
    browser.post("/api/connections/nous/check")
    for body in ({}, {"confirm": False}):
        refused = browser.post("/api/connections/nous/stop", json=body)
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "confirm_required"
        assert "diálogo" in refused.json()["error"]["message"]
    assert browser.post("/api/connections/nous/stop").status_code == 422, "no body is not a confirmation"
    assert browser.post("/api/connections/nous/stop", json={"confirm": "true"}).status_code == 422, "strict: a boolean"
    assert calls == []
    assert browser.get("/api/connections/nous").json()["linked_apps"]["state"] == "ready", "nothing was forgotten"


def test_api_stop_forgets_and_blocks_cloud_connectors(tmp_path):
    calls, flag = [], {}

    async def block():
        calls.append("block")
        flag["allowed"] = False  # what Core's Permisos write does to the service's permission
        return {"changed": True, "engine": "Aplicado en el motor de IA."}

    browser, runner, _, flag = api(tmp_path, block_cloud=block)
    runner.answers["status"] = {"ok": True, "apps": {}, "linked": [{"connector": "notion", "name": "Notion", "state": "linked"}]}
    browser.post("/api/connections/nous/check")
    stopped = browser.post("/api/connections/nous/stop", json={"confirm": True})
    assert stopped.status_code == 200 and stopped.headers["cache-control"] == "no-store, private"
    answer = stopped.json()
    assert calls == ["block"]
    assert answer["stopped"] == {"blocked": True, "engine": "Aplicado en el motor de IA."}
    assert answer["permission"]["allowed"] is False, "the answer already shows Permisos blocked"
    assert answer["linked_apps"] == {"state": "unchecked", "apps": []}
    requests = len(runner.requests)
    assert browser.post("/api/connections/nous/check").status_code == 403, "blocked: nothing reaches the engine"
    assert len(runner.requests) == requests


@pytest.mark.parametrize("outcome", ["raises", "no_hook"])
def test_api_stop_says_when_permisos_could_not_be_blocked(tmp_path, outcome):
    async def broken():
        raise OSError("disco lleno")

    browser, runner, _, _ = api(tmp_path, block_cloud=broken if outcome == "raises" else None)
    runner.answers["status"] = {"ok": True, "apps": {}, "linked": [{"connector": "notion", "name": "Notion", "state": "linked"}]}
    browser.post("/api/connections/nous/check")
    answer = browser.post("/api/connections/nous/stop", json={"confirm": True})
    assert answer.status_code == 200
    body = answer.json()
    assert body["stopped"] == {"blocked": False, "engine": None}
    assert body["linked_apps"] == {"state": "unchecked", "apps": []}, "what was read is forgotten either way"
    assert "disco lleno" not in answer.text


def test_api_stop_keeps_the_engine_message_short(tmp_path):
    async def block():
        return {"changed": True, "engine": "x" * 900}

    browser, _, _, _ = api(tmp_path, block_cloud=block)
    assert len(browser.post("/api/connections/nous/stop", json={"confirm": True}).json()["stopped"]["engine"]) == 300


def core_with_store(monkeypatch, tmp_path, mode):
    import core.websocket_server as server

    store = policy_store(tmp_path, mode)
    applied, reconciled = [], []

    async def apply():  # the real one writes the engine profile: never in tests
        applied.append(True)
        return "Aplicado en el motor de IA."

    async def reconcile(changed=None):
        reconciled.append(changed)

    monkeypatch.setattr(server, "_capability_store", store)
    monkeypatch.setattr(server, "_apply_engine_permissions", apply)
    monkeypatch.setattr(server, "_reconcile_runtime_capability_policy", reconcile)
    monkeypatch.setitem(server._api_cache, "capability:center", (0.0, {"vieja": True}))
    return server, store, applied, reconciled


def test_cores_stop_blocks_cloud_connectors_the_way_permisos_does(monkeypatch, tmp_path):
    server, store, applied, reconciled = core_with_store(monkeypatch, tmp_path, "allow")
    assert asyncio.run(server._block_cloud_connectors()) == {"changed": True, "engine": "Aplicado en el motor de IA."}
    assert cloud_mode(store) == "deny"
    assert "capability:center" not in server._api_cache, "Permisos shows the new choice at once"
    assert reconciled == [CAPABILITY] and applied == [True]
    assert asyncio.run(server._block_cloud_connectors()) == {"changed": False, "engine": None}
    assert applied == [True], "already blocked: the engine blocks were applied when it was set"


def test_cores_stop_route_is_wired_to_permisos(monkeypatch, tmp_path):
    server, store, applied, _ = core_with_store(monkeypatch, tmp_path, "allow")
    runner = Runner(status={"ok": True, "apps": {}}, read=both)
    nous = NousConnectorsService(tmp_path, invoke=runner, allowed=lambda: cloud_mode(store) == "allow",
                                 signed_in=lambda: True, hermes_home=tmp_path / "engine", clock=lambda: NOW)
    monkeypatch.setattr(server, "_nous_connectors", nous)
    monkeypatch.setattr(server, "_google_service", None)
    local = TestClient(server.app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000))
    assert local.post("/api/connections/nous/stop", json={}).status_code == 409
    assert cloud_mode(store) == "allow" and applied == []
    answer = local.post("/api/connections/nous/stop", json={"confirm": True})
    assert answer.status_code == 200
    assert answer.json()["stopped"] == {"blocked": True, "engine": "Aplicado en el motor de IA."}
    assert answer.json()["permission"]["allowed"] is False
    assert cloud_mode(store) == "deny" and applied == [True]
    remote = TestClient(server.app, base_url="http://127.0.0.1:8765", client=("192.168.1.20", 50000))
    assert remote.post("/api/connections/nous/stop", json={"confirm": True}).status_code in (403, 421)
