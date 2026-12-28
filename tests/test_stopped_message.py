"""A message the person stopped stays in the chat, and half an emoji does not break the turn."""

from __future__ import annotations

import asyncio

import pytest

from tests.test_f03b_vision_snapshot import core, turn  # noqa: F401


def _stop(core, agent, text, **kwargs):
    async def scenario():
        started = asyncio.Event()

        async def think(*args, **options):
            started.set()
            await asyncio.Event().wait()

        agent._think = think
        task = asyncio.create_task(core.server._handle_user_text_unlocked(core.surface(), text, **kwargs))
        await asyncio.wait_for(started.wait(), 10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(scenario())


def test_a_stopped_message_is_kept_once_without_an_answer(core, turn):
    _stop(core, turn, "cuéntame algo largo")
    assert turn.memory.recalled == [("user", "cuéntame algo largo")]
    assert turn._current_turn_task is None


def test_an_app_message_is_kept_by_its_visible_line(core, turn):
    _stop(core, turn, "[marco para el motor] hola", memory_text="Recetas: hola")
    assert turn.memory.recalled == [("user", "Recetas: hola")]


@pytest.mark.parametrize("sent, taken", [("hola \ud83d", "hola "), ("\ude00 qué tal", " qué tal"), ("hola 😀", "hola 😀")],
                         ids=["first half", "second half", "whole"])
def test_half_an_emoji_never_reaches_the_turn(core, turn, monkeypatch, sent, taken):
    seen = []
    monkeypatch.setattr(core.server, "_handle_user_text", lambda websocket, text, **kwargs: seen.append(text))
    monkeypatch.setattr(core.server, "_spawn_turn", lambda started: None)
    asyncio.run(core.server._handle_face_message(core.surface(), {"type": "user_text", "payload": {"text": sent}}))
    assert seen == [taken]
