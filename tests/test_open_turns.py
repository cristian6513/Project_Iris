"""«Detener», and the question that a reloaded or a second window did not show (2026-12-22)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from starlette.websockets import WebSocketDisconnect

from core.agent import IRISAgent
from core.open_turns import OpenTurns, message_id_of
from tests.test_f03b_vision_snapshot import Agent, core  # noqa: F401

QUESTION = "pregunta-0001"


class Window:
    """One open page: it hears what Core broadcasts."""

    def __init__(self, host="127.0.0.1"):
        self.client = SimpleNamespace(host=host)
        self.events: list[dict] = []

    async def send_text(self, message):
        self.events.append(json.loads(message))

    async def send_json(self, message):
        self.events.append(message)

    def heard(self, kind):
        return [event["payload"] for event in self.events if event["type"] == kind]


@pytest.fixture
def world(core, monkeypatch):  # noqa: F811
    """Core's real turn, stop and broadcast; only the engine and the voice are fake."""
    server = core.server
    agent = Agent()
    agent._conversation_lock = asyncio.Lock()
    agent.engine_stops = []
    agent.voice_stops = []

    async def stop_run():
        agent.engine_stops.append(True)

    async def stop_voice():
        agent.voice_stops.append(True)

    async def running_turn_superseded():
        return False

    agent.bridge.stop_current_run = stop_run
    agent.bridge.running_turn_superseded = running_turn_superseded
    agent.tts = SimpleNamespace(stop=stop_voice)
    agent.interrupt = lambda **options: IRISAgent.interrupt(agent, **options)
    stored: list[dict] = []

    async def remember(role, text, **kwargs):
        stored.append({"role": role, "content": text, "timestamp": server.time.time()})

    async def recall(session_id, limit):
        return [dict(row) for row in stored if row["role"] != "system"]

    agent.memory = SimpleNamespace(remember=remember, recall=recall)
    monkeypatch.setattr(server.app.state, "agent", agent, raising=False)
    monkeypatch.setattr(server, "_open_turns", OpenTurns())
    windows = [Window(), Window()]
    monkeypatch.setattr(server, "_connected_clients", set(windows))
    core.agent = agent

    async def say(window, text, message_id=None):
        """A message typed in a window; returns the task of its turn once it started."""
        before = set(server._background_turns)
        payload = {"text": text, **({"message_id": message_id} if message_id else {})}
        await server._handle_face_message(window, {"type": "user_text", "payload": payload})
        [task] = server._background_turns - before
        return task

    def questions():
        return [row["content"] for row in stored if row["role"] == "user"]

    def hold(*texts):
        """The engine does not answer these until it is stopped."""
        think = agent._think

        async def slow(text, *args, **kwargs):
            if text in texts:
                agent.thinking.set()
                await asyncio.Event().wait()
            return await think(text, *args, **kwargs)

        agent.thinking = asyncio.Event()
        agent._think = slow

    return SimpleNamespace(server=server, agent=agent, stored=stored, questions=questions, windows=windows,
                           a=windows[0], b=windows[1], say=say, hold=hold, core=core)


def run(scenario):
    asyncio.run(asyncio.wait_for(scenario, 20))


async def finish(*tasks):
    await asyncio.wait(tasks, timeout=10)
    assert all(task.done() for task in tasks)


async def press_stop(world, turn=None):
    await world.server._handle_face_message(world.a, {"type": "barge_in", "payload": {} if turn is None else {"turn": turn}})


# ── The question in every window ──────────────────────────────────────────


def test_a_question_reaches_every_window_once_with_the_senders_id(world):
    async def scenario():
        await finish(await world.say(world.a, "  hola  ", QUESTION))
        for window in world.windows:
            [question] = window.heard("user_message")
            assert (question["text"], question["message_id"]) == ("hola", QUESTION)
            assert question["turn"] == window.heard("turn_started")[0]["turn"]
        assert world.questions() == ["hola"]

    run(scenario())


def test_a_window_that_sends_no_id_gets_one_and_a_strange_one_is_not_used():
    assert message_id_of("abcdef-12345678") == "abcdef-12345678"
    for strange in (None, 7, "", "corto", "x" * 65, "<img src=x>", ["abcdefgh"]):
        made = message_id_of(strange)
        assert made != strange and len(made) == 32


def test_an_app_message_is_shown_by_its_visible_line(world):
    async def scenario():
        await finish(asyncio.ensure_future(world.server._handle_user_text(
            world.a, "[marco para el motor] hola", memory_text="Recetas: hola", message_id=QUESTION)))
        assert [q["text"] for q in world.b.heard("user_message")] == ["Recetas: hola"]
        assert "marco para el motor" not in json.dumps(world.b.events)

    run(scenario())


def test_an_empty_message_shows_nothing(world):
    async def scenario():
        await finish(asyncio.ensure_future(world.server._handle_user_text(world.a, "   ")))
        assert world.b.heard("user_message") == [] and world.stored == []

    run(scenario())


class Page(Window):
    """A page that opens: connects, hears its first messages and leaves."""

    headers: dict = {}
    query_params: dict = {}
    cookies: dict = {}
    url = SimpleNamespace(hostname="127.0.0.1", scheme="ws", port=8911)

    async def accept(self, subprotocol=None):
        return None

    async def receive(self):
        raise WebSocketDisconnect(1000)


async def open_page(world):
    page = Page()
    await world.server.websocket_endpoint(page)
    [hello] = page.heard("hello")
    history = page.heard("chat_history")
    return hello["turns"], history[0]["messages"] if history else []


def test_a_window_opened_halfway_shows_the_question_and_the_open_turn(world):
    async def scenario():
        world.hold("lenta")
        slow = await world.say(world.a, "lenta", QUESTION)
        await world.agent.thinking.wait()
        waiting = await world.say(world.a, "detrás", "pregunta-0002")
        await asyncio.sleep(0.05)
        turns, history = await open_page(world)
        assert [(row["content"], row["message_id"]) for row in history] == [
            ("lenta", QUESTION), ("detrás", "pregunta-0002")]
        assert [turn["turn"] for turn in turns] == [q["turn"] for q in world.b.heard("user_message")]
        assert [turn["turn"] for turn in turns] == [row["turn"] for row in history]
        assert turns[0]["elapsed_ms"] >= 40 and turns[1]["elapsed_ms"] == 0
        await press_stop(world, turns[0]["turn"])
        await finish(slow, waiting)
        # Stored now: a page opened later shows each one once, and no turn.
        turns, history = await open_page(world)
        assert turns == []
        assert [row["content"] for row in history if row["role"] == "user"] == ["lenta", "detrás"]

    run(scenario())


def test_a_question_already_stored_is_not_added_again():
    turns = OpenTurns(clock=lambda: 10.0)
    turn = turns.begin(3, message_id=QUESTION)
    turn.text, turn.said_at = "hola", 100.0
    old = {"role": "user", "content": "hola", "timestamp": 50.0}
    stored = {"role": "user", "content": "hola", "timestamp": 101.0}
    assert [row.get("message_id") for row in turns.with_questions([old, stored], [turn])] == [None, QUESTION]
    # The same words said before are another message.
    assert [row.get("message_id") for row in turns.with_questions([old], [turn])] == [None, QUESTION]
    assert "message_id" not in stored


def test_the_open_turn_says_the_tool_in_use_and_when_the_reply_shows():
    turns = OpenTurns(clock=lambda: 10.0)
    turn = turns.begin(3)
    turns.running(turn)
    turns.observe("tool_progress", {"tool": "terminal", "status": "running"}, 3)
    assert turns.snapshot() == [{"turn": 3, "elapsed_ms": 0, "tool": "terminal", "replied": False}]
    turns.observe("tool_progress", {"tool": "terminal", "status": "completed"}, 3)
    assert turns.snapshot()[0]["tool"] == ""
    assert turn.acted is True
    turns.observe("tool_progress", {"tool": "terminal", "status": "tool.started"}, 3)  # the other shape
    turns.observe("tool_progress", {"tool": "_thinking", "status": "running"}, 3)
    assert turns.snapshot()[0]["tool"] == "terminal"
    turns.observe("speech_start", {"text": "Listo."}, None)  # a notice, not this reply
    assert turns.snapshot()[0]["replied"] is False
    turns.observe("speech_start", {"text": "Listo."}, 3)
    assert turns.snapshot()[0]["replied"] is True


def test_only_a_reply_to_a_turn_carries_its_number(world):
    async def scenario():
        await world.server.broadcast_to_face("speech_start", {"text": "Aviso."})
        assert "turn" not in world.b.heard("speech_start")[0]

        async def respond(response, **kwargs):
            await world.server.broadcast_to_face("speech_start", {"text": response["texto_hablado"]})

        world.agent._respond = respond
        await finish(await world.say(world.a, "hola"))
        assert world.b.heard("speech_start")[1]["turn"] == world.b.heard("turn_started")[0]["turn"]

    run(scenario())


# ── «Detener» ─────────────────────────────────────────────────────────────


def test_stopping_ends_the_turn_keeps_the_question_and_the_next_message_works(world):
    async def scenario():
        world.hold("lenta")
        slow = await world.say(world.a, "lenta")
        await world.agent.thinking.wait()
        number = world.a.heard("turn_started")[0]["turn"]
        await press_stop(world, number)
        await finish(slow)
        assert slow.cancelled() and world.agent.engine_stops == [True] and world.agent.voice_stops == [True]
        for window in world.windows:
            assert window.heard("turn_ended") == [{"turn": number, "stopped": True, "replied": False, "acted": False}]
        assert world.questions() == ["lenta"]
        await finish(await world.say(world.a, "hola"))
        assert world.questions() == ["lenta", "hola"] and len(world.agent.responses) == 1
        assert "stopped" not in world.a.heard("turn_ended")[1]

    run(scenario())


def test_stopping_never_touches_the_messages_that_wait(world):
    async def scenario():
        world.hold("lenta")
        slow = await world.say(world.a, "lenta")
        await world.agent.thinking.wait()
        waiting = await world.say(world.a, "detrás")
        await press_stop(world, world.a.heard("turn_started")[0]["turn"])
        await finish(slow, waiting)
        assert slow.cancelled() and not waiting.cancelled()
        assert [thought["text"] for thought in world.agent.thoughts] == ["detrás"]

    run(scenario())


def test_a_late_click_does_not_stop_the_next_turn(world):
    async def scenario():
        world.hold("lenta")
        await finish(await world.say(world.a, "rápida"))
        finished = world.a.heard("turn_ended")[0]["turn"]
        slow = await world.say(world.a, "lenta")
        await world.agent.thinking.wait()
        await press_stop(world, finished)
        assert not slow.cancelling() and world.agent.engine_stops == []
        await press_stop(world)  # a caller that names no turn stops the one going on
        await finish(slow)
        assert slow.cancelled()

    run(scenario())


def test_a_message_that_waits_can_be_stopped_without_touching_the_one_being_answered(world):
    async def scenario():
        world.hold("lenta")
        slow = await world.say(world.a, "lenta")
        await world.agent.thinking.wait()
        waiting = await world.say(world.a, "detrás")
        await asyncio.sleep(0.05)
        await press_stop(world, world.a.heard("turn_started")[1]["turn"])
        await finish(waiting)
        assert waiting.cancelled() and not slow.done() and world.agent.engine_stops == []
        assert world.questions() == ["detrás"]
        slow.cancel()
        await finish(slow)

    run(scenario())


def test_stopping_while_a_result_is_told_aloud_silences_it_too(world):
    """The message waits behind the result of a background task: the button silences that voice."""
    async def scenario():
        presenting = asyncio.create_task(asyncio.Event().wait())
        async with world.agent._conversation_lock:
            world.agent._current_turn_task = presenting
            waiting = await world.say(world.a, "hola")
            await asyncio.sleep(0.05)
            await press_stop(world, world.a.heard("turn_started")[0]["turn"])
            await finish(waiting, presenting)
        assert waiting.cancelled() and presenting.cancelled() and world.agent.voice_stops == [True]
        assert world.questions() == ["hola"]

    run(scenario())


def test_stopping_only_the_voice_says_that_the_reply_is_in_the_chat(world):
    async def scenario():
        speaking = asyncio.Event()

        async def respond(response, **kwargs):
            await world.server.broadcast_to_face("speech_start", {"text": response["texto_hablado"]})
            speaking.set()
            await asyncio.Event().wait()

        world.agent._respond = respond
        task = await world.say(world.a, "hola", QUESTION)
        await speaking.wait()
        _, history = await open_page(world)  # stored while she still talks: once, with its id
        assert [row["message_id"] for row in history if row["role"] == "user"] == [QUESTION]
        await press_stop(world, world.a.heard("turn_started")[0]["turn"])
        await finish(task)
        [ended] = world.b.heard("turn_ended")
        assert ended["stopped"] is True and ended["replied"] is True
        assert [row["role"] for row in world.stored if row["role"] != "system"] == ["user", "IRIS"]

    run(scenario())


def test_a_failed_turn_keeps_its_question_once(world):
    async def scenario():
        async def fail(*args, **kwargs):
            raise RuntimeError("sin red")

        world.agent._think = fail
        await finish(await world.say(world.a, "hola"))
        assert world.questions() == ["hola"]
        [ended] = world.a.heard("turn_ended")
        assert "stopped" not in ended

    run(scenario())


def test_stopping_leaves_a_background_task_working(world, monkeypatch):
    async def scenario():
        cancelled = []
        world.hold("lenta")
        slow = await world.say(world.a, "lenta")
        await world.agent.thinking.wait()
        monkeypatch.setattr(world.server, "_background_runtime", SimpleNamespace(
            cancel=lambda *args: cancelled.append(args), release=lambda *args: cancelled.append(args)))
        await press_stop(world, world.a.heard("turn_started")[0]["turn"])
        await finish(slow)
        assert cancelled == []

    run(scenario())


@pytest.mark.parametrize("event", ["manual_voice.transcript", "voice.transcript"])
def test_stopping_a_spoken_turn_leaves_the_voice_working(world, monkeypatch, event):
    """The turn ran inside the worker that hands out every voice event, and cancelling it left IRIS deaf."""
    async def scenario():
        monkeypatch.setattr(world.server, "_game_sessions", SimpleNamespace(
            session=None, for_owner=lambda owner: None, release_turn=lambda task: None, commentary=SimpleNamespace(
                begin_human=lambda task: asyncio.sleep(0), end_human=lambda task: None)))
        monkeypatch.setattr(world.server.app.state, "hermes_wake", None, raising=False)
        world.hold("lenta")
        said = []

        async def worker():
            for text in ("lenta", "hola"):
                await world.server.handle_hermes_wake_event(event, {"text": text, "accepted": True})
                said.append(text)

        voice = asyncio.create_task(worker())
        await world.agent.thinking.wait()
        await press_stop(world, world.a.heard("turn_started")[0]["turn"])
        await finish(voice)
        assert not voice.cancelled() and said == ["lenta", "hola"]
        ids = [heard["message_id"] for heard in world.b.heard("voice_transcript")]
        assert ids == [question["message_id"] for question in world.b.heard("user_message")]

    run(scenario())


def test_closing_the_voice_worker_still_ends_its_turn(world):
    async def scenario():
        world.hold("lenta")
        voice = asyncio.create_task(world.server._spoken_turn("lenta", QUESTION))
        await world.agent.thinking.wait()
        [turn] = world.server._background_turns
        voice.cancel()
        await finish(voice, turn)
        assert voice.cancelled() and turn.cancelled()

    run(scenario())
