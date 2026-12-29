"""Nobody has connected Google yet: Calendario, Correo and the Bandeja start calm; real failures still speak."""
from __future__ import annotations

import asyncio

import pytest

from core.calendar_service import CalendarService
from core.google_connections import GoogleConnectionsService
from core.google_store import AuthorizationCandidate, GoogleStore
from core.google_contracts import requested_scopes
from core.google_worker_client import GoogleWorkerClient
from core.inbox_api import InboxService
from core.mail_classification import MailClassificationRuntime
from core.mail_service import MailService

RANGE = ("2026-12-01", "2027-01-01", "UTC")


def owner(home, **options):
    """The service of a new profile: no Google client saved and no account."""
    home.mkdir(exist_ok=True)
    worker = GoogleWorkerClient(client=None, command=lambda: ["synthetic-never-executed"])
    return GoogleConnectionsService(home, worker=worker, **{"client_configurable": True, **options})


def connect(home):
    store = GoogleStore.for_profile(home)
    scopes = requested_scopes(["calendar.read", "gmail.read"])
    return store.commit_authorization(AuthorizationCandidate(
        client_id="synthetic-client", issuer="https://accounts.google.com", subject="synthetic-sub",
        email="test@example.test", requested_scopes=scopes, granted_scopes=scopes, credential=b"synthetic"))


def read(service, nous=None):
    async def run():
        try:
            return (await CalendarService(service, nous=nous).snapshot(*RANGE), await MailService(service, nous=nous).snapshot())
        finally:
            if service is not None:
                await service.close()
    return asyncio.run(run())


def test_a_new_profile_invites_to_connect_and_warns_about_nothing(tmp_path):
    calendar, mail = read(owner(tmp_path / "profile"))
    assert calendar["needs_account"] is True and calendar["warnings"] == [] and calendar["complete"] is True
    assert mail["needs_account"] is True and mail["warnings"] == []
    # Not available still: reminders must not take the empty agenda as a confirmed one.
    assert calendar["available"] is False and mail["available"] is False
    assert calendar["calendar_keys"] is None and calendar["connected_account_ids"] is None


def test_an_account_without_its_google_client_is_still_reported(tmp_path):
    home = tmp_path / "profile"
    service = owner(home)
    connect(home)
    calendar, mail = read(service)
    assert calendar["needs_account"] is False and mail["needs_account"] is False
    assert [item["code"] for item in calendar["warnings"]][-1] == "client_unavailable" and calendar["complete"] is False


@pytest.mark.parametrize("broken", ["damaged client", "engine without the worker", "no service"])
def test_what_is_really_broken_is_still_reported(tmp_path, broken):
    if broken == "no service":
        service = None
    elif broken == "damaged client":
        service = owner(tmp_path / "profile")
        service._client_problem = service._client_loaded = True
    else:
        service = owner(tmp_path / "profile", client_source="personal")
    calendar, mail = read(service)
    assert calendar["needs_account"] is False and mail["needs_account"] is False
    assert [item["code"] for item in calendar["warnings"]] == ["client_unavailable"]


class Nous:
    """Nous accounts in use that nobody has read since IRIS started."""

    def __init__(self, **cache):
        self.cache = {"available": False, "accounts": [], "calendars": [], "messages": [], "warnings": [], **cache}

    async def calendar_cache(self):
        return self.cache

    async def mail_cache(self):
        return self.cache


def test_nous_accounts_not_read_yet_are_not_a_first_use(tmp_path):
    calendar, mail = read(owner(tmp_path / "one"), Nous(pending=True, unread=True))
    assert calendar["needs_account"] is False and mail["needs_account"] is False
    assert [item["code"] for item in calendar["warnings"]] == ["nous_pending"]
    unread, _ = read(owner(tmp_path / "two"), Nous(unread=True))
    # «Actualizar» reads them; Google's absence is nothing to say to a person who uses Nous.
    assert unread["needs_account"] is False and unread["nous_unread"] is True
    assert unread["warnings"] == [] and unread["complete"] is False


def inbox(runtime):
    return InboxService(store=lambda: None, store_problem=lambda: "", mail=lambda: runtime).snapshot()["sources"]["gmail"]


def test_the_bandeja_of_a_new_profile_has_no_mail_problem(tmp_path):
    service = owner(tmp_path / "profile")
    runtime = MailClassificationRuntime(tmp_path / "profile", google=lambda: service)
    try:
        assert inbox(runtime) == {"status": "ok", "message": ""}
    finally:
        asyncio.run(runtime.close())
        asyncio.run(service.close())


def test_the_bandeja_still_says_when_sorted_accounts_cannot_be_read(tmp_path, monkeypatch):
    service = owner(tmp_path / "profile")
    runtime = MailClassificationRuntime(tmp_path / "profile", google=lambda: service)
    settings = runtime._store.settings()
    binding = {"generation": 1, "revision": 1}
    monkeypatch.setattr(runtime._store, "settings", lambda: {**settings, "bindings": {"gacc_" + "a" * 32: binding}})
    try:
        assert inbox(runtime)["status"] == "unavailable"
    finally:
        asyncio.run(runtime.close())
        asyncio.run(service.close())
