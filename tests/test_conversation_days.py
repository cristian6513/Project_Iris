"""One conversation per day (QA31, 2026-11-28: «busqué conversaciones anteriores y no había ninguna»).

Hermes' session_search leaves out the session it runs in. IRIS sent every chat turn to one
durable session, so earlier days were never "another conversation" Iris could find. Now the
first turn of a new day goes to a new session; the earlier one stays in Hermes, untouched.
The bridge runs over a real httpx client and a mock transport (as the F01 transport suite).
"""

from __future__ import annotations

import asyncio
from datetime import datetime

import httpx
import pytest

from core import conversation_days
from core import hermes_bridge as bridge_module
from test_hermes_session_transport import FakeHermes, make_bridge, run

YESTERDAY_EVENING = datetime(2026, 11, 28, 21, 30).timestamp()
TODAY_MORNING = datetime(2026, 11, 29, 9, 15).timestamp()


@pytest.fixture(autouse=True)
def _prepared_api_tools(monkeypatch):
    # The tool policy has its own suite; these tests never configure a real Hermes.
    monkeypatch.setattr(bridge_module, "keep_unusable_tools_off", lambda profile=None: True)


@pytest.fixture
def clock(monkeypatch):
    now = {"t": TODAY_MORNING}
    monkeypatch.setattr(conversation_days, "_clock", lambda: now["t"])
    return now


class SessionsHermes(FakeHermes):
    """FakeHermes plus ``GET /api/sessions/{id}`` answering the rows in ``self.rows``."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rows: dict[str, dict] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and "/api/sessions/" in path and not path.endswith("/messages"):
            session_id = path.split("/api/sessions/")[1]
            self.requests.append((request.method, path, {}))
            row = self.rows.get(session_id)
            if row is None:
                return httpx.Response(404, json={"error": {"message": "Session not found"}})
            return httpx.Response(200, json={"object": "hermes.session", "session": {"id": session_id, **row}})
        return super().__call__(request)


def at(year, month, day, hour, minute=0) -> float:
    return datetime(year, month, day, hour, minute).timestamp()


# ── The rule ─────────────────────────────────────────────────────────────


def test_the_day_starts_at_four_in_the_morning():
    assert conversation_days.day_start(at(2026, 11, 29, 3, 59)) == at(2026, 11, 28, 4)
    assert conversation_days.day_start(at(2026, 11, 29, 4, 0)) == at(2026, 11, 29, 4)
    assert conversation_days.day_start(at(2026, 11, 29, 23, 50)) == at(2026, 11, 29, 4)


@pytest.mark.parametrize(("last", "moment", "new_day"), [
    (None, at(2026, 11, 29, 9), False),                       # unknown or empty: keep it
    (at(2026, 11, 29, 8), at(2026, 11, 29, 9), False),        # earlier today
    (at(2026, 11, 28, 23, 50), at(2026, 11, 29, 0, 20), False),  # past midnight: same day
    (at(2026, 11, 28, 21, 30), at(2026, 11, 29, 9, 15), True),   # yesterday evening, this morning
    (at(2026, 11, 29, 3, 50), at(2026, 11, 29, 4, 10), False),   # still talking at 4: not cut
    (at(2026, 11, 29, 2, 0), at(2026, 11, 29, 4, 30), True),     # quiet since before 4
    (at(2026, 11, 20, 12), at(2026, 11, 29, 9), True),           # days ago
])
def test_a_new_day_needs_activity_before_four_and_an_hour_of_quiet(last, moment, new_day):
    assert conversation_days.is_new_day(last, moment) is new_day


@pytest.mark.parametrize(("row", "expected"), [
    ({"message_count": 4, "last_active": 1764361800.5}, 1764361800.5),
    ({"message_count": 4, "last_active": 1764361800500}, 1764361800.5),  # milliseconds
    ({"message_count": 4, "last_active": None, "started_at": 1764361000}, 1764361000.0),
    ({"message_count": 4, "last_active": "2025-11-28T20:30:00+00:00"},
     datetime.fromisoformat("2025-11-28T20:30:00+00:00").timestamp()),
    ({"message_count": 0, "last_active": 1764361800}, None),  # an empty session is used, not left
    ({"last_active": 1764361800}, None),
    ({"message_count": 2}, None),
    (None, None),
])
def test_hermes_says_when_a_session_last_spoke(row, expected):
    assert conversation_days.last_active_of(row) == expected


def test_a_day_session_id_is_readable_and_unique():
    first = conversation_days.day_session_id("IRIS-iris", TODAY_MORNING)
    second = conversation_days.day_session_id("IRIS-iris", TODAY_MORNING)
    assert first.startswith("IRIS-iris-20261129-") and len(first) == len("IRIS-iris-20261129-") + 8
    assert first != second
    from core.hermes_continuity import valid_session_id

    assert valid_session_id(first)


# ── The bridge ───────────────────────────────────────────────────────────


def test_a_new_day_sends_the_turn_to_a_new_session_and_leaves_yesterdays(tmp_path, clock):
    hermes = SessionsHermes("locked_completed.sse")
    bridge = make_bridge(tmp_path, hermes)
    bridge._last_active = YESTERDAY_EVENING
    token = bridge.conversation_context["token"]

    fresh = bridge.start_day_session()

    assert fresh.startswith("IRIS-iris-20261129-") and bridge.session_id == fresh
    assert bridge.conversation_context["token"] == token  # same visible conversation, like compression
    assert bridge._request_headers()["X-Hermes-Session-Id"] == fresh
    assert bridge._request_headers()["X-Hermes-Session-Key"] == "agent:main:iris:dm:iris"  # memory scope kept
    reply = run(bridge)
    assert reply["_model_turn"]["status"] == "completed"
    assert hermes.bodies("/api/sessions") == [{"id": fresh, "source": "api_server"}]
    assert [path for method, path, _ in hermes.requests if path.endswith("/chat/stream")] == [
        f"/api/sessions/{fresh}/chat/stream"]
    # Nothing went to yesterday's session: no write, no delete, no rename.
    assert not [path for method, path, _ in hermes.requests if "IRIS-iris/" in path or path.endswith("/IRIS-iris")]


def test_the_same_day_and_unknown_activity_keep_the_conversation(tmp_path, clock):
    bridge = make_bridge(tmp_path, SessionsHermes())
    bridge._last_active = at(2026, 11, 29, 8, 0)
    assert bridge.start_day_session() == "" and bridge.session_id == "IRIS-iris"
    bridge._last_active = None
    assert bridge.start_day_session() == "" and bridge.session_id == "IRIS-iris"
    asyncio.run(bridge._client.aclose())


def test_every_turn_marks_the_conversation_active_now(tmp_path, clock):
    bridge = make_bridge(tmp_path, SessionsHermes("locked_completed.sse"))
    bridge._last_active = YESTERDAY_EVENING
    clock["t"] = at(2026, 11, 28, 23, 0)  # still yesterday
    run(bridge)
    assert bridge._last_active == at(2026, 11, 28, 23, 0)


def test_the_conversation_model_rides_into_the_new_day(tmp_path, clock):
    hermes = SessionsHermes("locked_completed.sse")
    bridge = make_bridge(tmp_path, hermes)
    bridge.model_selection.store.set_selection(None, "IRIS-iris", "fake-b", "beta-1")
    bridge._last_active = YESTERDAY_EVENING

    fresh = bridge.start_day_session()
    reply = run(bridge)

    assert bridge.model_selection.store.selection(None, fresh) == {"provider": "fake-b", "model": "beta-1"}
    body = hermes.bodies("/chat/stream")[0]
    assert (body["provider"], body["model"], body["require_model_lock"]) == ("fake-b", "beta-1", True)
    assert reply["_model_turn"]["confirmed"] is True


def test_a_named_profile_keeps_its_route_into_the_new_day(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(bridge_module, "_named_profile_route", lambda name: (name or None, f"key-{name}", ""))
    hermes = SessionsHermes("locked_completed.sse")
    hermes.profile_defaults = {"/p/coder": {"provider": "fake-a", "model": "alpha-1"}}
    bridge = make_bridge(tmp_path, hermes)
    bridge.start_new_session("coder")
    bridge._last_active = YESTERDAY_EVENING

    fresh = bridge.start_day_session()
    run(bridge)

    assert bridge.active_profile == "coder"
    chat = [(path, auth) for path, auth in hermes.auth if path.endswith("/chat/stream")]
    assert chat == [(f"/p/coder/api/sessions/{fresh}/chat/stream", "Bearer key-coder")]


def test_a_restored_conversation_from_yesterday_starts_anew_today(tmp_path, clock):
    hermes = SessionsHermes()
    hermes.rows["IRIS-iris-20261128-aaaa1111"] = {"message_count": 6, "last_active": YESTERDAY_EVENING}
    bridge = make_bridge(tmp_path, hermes)

    assert asyncio.run(bridge.restore_session("IRIS-iris-20261128-aaaa1111")) is True
    assert bridge._last_active == YESTERDAY_EVENING
    assert bridge.start_day_session().startswith("IRIS-iris-20261129-")
    asyncio.run(bridge._client.aclose())


def test_a_restored_empty_conversation_is_used_not_left_behind(tmp_path, clock):
    hermes = SessionsHermes()
    hermes.rows["api_1764000000_abcd"] = {"message_count": 0, "started_at": YESTERDAY_EVENING}
    bridge = make_bridge(tmp_path, hermes)

    assert asyncio.run(bridge.restore_session("api_1764000000_abcd")) is True
    assert bridge.start_day_session() == "" and bridge.session_id == "api_1764000000_abcd"
    asyncio.run(bridge._client.aclose())


def test_a_conversation_the_person_opens_continues_whatever_its_day(tmp_path, clock):
    bridge = make_bridge(tmp_path, SessionsHermes())
    bridge._last_active = YESTERDAY_EVENING
    bridge.resume_session("IRIS-iris-20261120-bbbb2222")  # Perfiles y sesiones → Continuar
    assert bridge.start_day_session() == "" and bridge.session_id == "IRIS-iris-20261120-bbbb2222"
    asyncio.run(bridge._client.aclose())


def test_without_a_saved_pointer_hermes_tells_when_the_old_single_session_spoke(tmp_path, clock):
    """The upgrade: everything lived in IRIS-<name>; it is kept and today starts a new one."""
    hermes = SessionsHermes()
    hermes.rows["IRIS-iris"] = {"message_count": 240, "last_active": at(2026, 11, 27, 18, 0)}
    bridge = make_bridge(tmp_path, hermes)
    asyncio.run(bridge.learn_activity())
    assert bridge._last_active == at(2026, 11, 27, 18, 0)
    assert bridge.start_day_session().startswith("IRIS-iris-20261129-")

    missing = make_bridge(tmp_path, SessionsHermes())  # a fresh install: no session yet
    asyncio.run(missing.learn_activity())
    assert missing._last_active is None and missing.start_day_session() == ""
    asyncio.run(bridge._client.aclose())
    asyncio.run(missing._client.aclose())


def test_wake_sessions_start_empty_and_are_not_rotated_on_their_first_turn(tmp_path, clock):
    bridge = make_bridge(tmp_path, SessionsHermes())
    bridge._last_active = YESTERDAY_EVENING
    voice = bridge.start_new_session()["session_id"]
    assert bridge.start_day_session() == "" and bridge.session_id == voice
    asyncio.run(bridge._client.aclose())


# ── The agent ────────────────────────────────────────────────────────────


class Preferences:
    def __init__(self, saved: dict | None = None):
        self.saved = dict(saved or {})
        self.writes: list[tuple[str, str]] = []

    async def get_preference(self, key, default=""):
        return self.saved.get(key, default)

    async def save_preference(self, key, value):
        self.saved[key] = value
        self.writes.append((key, value))


def agent_for(bridge, preferences: Preferences):
    from core.agent import IRISAgent
    from core.fallback import FallbackEngine

    agent = IRISAgent.__new__(IRISAgent)
    agent.bridge, agent.memory, agent.fallback = bridge, preferences, FallbackEngine()
    agent._session_id = "default"
    agent._continuity_active = False
    agent._conversation_restored = False
    agent._build_emotion_context = lambda: ""
    agent._on_tool_progress = lambda event: None
    return agent


def test_the_agent_saves_todays_conversation_before_sending_the_first_turn(tmp_path, clock):
    hermes = SessionsHermes("locked_completed.sse")
    hermes.rows["IRIS-iris"] = {"message_count": 12, "last_active": YESTERDAY_EVENING}
    bridge = make_bridge(tmp_path, hermes)
    preferences = Preferences()
    agent = agent_for(bridge, preferences)
    saved_when_sent = []
    hermes.on_stream = lambda: saved_when_sent.append(dict(preferences.saved))

    async def go():
        try:
            assert await agent._restore_conversation() is False  # no pointer: Hermes' row decides
            first = await agent._think("buenos días")
            second = await agent._think("¿seguimos?")
            return first, second
        finally:
            await bridge._client.aclose()

    first, second = asyncio.run(go())
    today = bridge.session_id
    assert today.startswith("IRIS-iris-20261129-") and agent._session_id == today and agent._continuity_active
    assert preferences.writes == [("continuity.active_session_id", today)]
    assert saved_when_sent[0] == {"continuity.active_session_id": today}  # saved before the turn left
    assert [path for _m, path, _b in hermes.requests if path.endswith("/chat/stream")] == [
        f"/api/sessions/{today}/chat/stream"] * 2
    assert first["texto_hablado"] and second["texto_hablado"]


def test_a_restart_the_same_day_continues_todays_conversation(tmp_path, clock):
    hermes = SessionsHermes("locked_completed.sse")
    today = "IRIS-iris-20261129-cccc3333"
    hermes.rows[today] = {"message_count": 4, "last_active": at(2026, 11, 29, 8, 50)}
    bridge = make_bridge(tmp_path, hermes)
    preferences = Preferences({"continuity.active_session_id": today})
    agent = agent_for(bridge, preferences)

    async def go():
        try:
            assert await agent._restore_conversation() is True
            await agent._think("sigo aquí")
        finally:
            await bridge._client.aclose()

    asyncio.run(go())
    assert bridge.session_id == today and preferences.writes == []


def test_hermes_down_at_boot_restores_on_the_first_turn_that_reaches_it(tmp_path, clock):
    hermes = SessionsHermes("locked_completed.sse")
    saved = "IRIS-iris-20261129-dddd4444"
    hermes.rows[saved] = {"message_count": 4, "last_active": at(2026, 11, 29, 8, 50)}
    bridge = make_bridge(tmp_path, hermes)
    preferences = Preferences({"continuity.active_session_id": saved})
    agent = agent_for(bridge, preferences)

    async def go():
        try:
            bridge._is_available = False
            assert await agent._restore_conversation() is False
            assert agent._conversation_restored is False
            bridge._is_available = True
            await agent._think("ya estás?")
        finally:
            await bridge._client.aclose()

    asyncio.run(go())
    assert bridge.session_id == saved and agent._session_id == saved
    assert preferences.saved["continuity.active_session_id"] == saved
    assert [path for _m, path, _b in hermes.requests if path.endswith("/chat/stream")] == [
        f"/api/sessions/{saved}/chat/stream"]


def test_a_late_restore_never_overrides_a_conversation_wake_or_continuity_chose(tmp_path, clock):
    hermes = SessionsHermes("locked_completed.sse")
    hermes.rows["IRIS-iris-20261129-eeee5555"] = {"message_count": 4, "last_active": at(2026, 11, 29, 8, 50)}
    bridge = make_bridge(tmp_path, hermes)
    agent = agent_for(bridge, Preferences({"continuity.active_session_id": "IRIS-iris-20261129-eeee5555"}))
    voice = bridge.start_new_session()["session_id"]  # Wake, before Hermes answered Core's boot

    async def go():
        try:
            await agent._think("hola")
        finally:
            await bridge._client.aclose()

    asyncio.run(go())
    assert bridge.session_id == voice
    assert not [path for _m, path, _b in hermes.requests if path.endswith("eeee5555")]
