"""A dangerous command in the chat: Iris asks in her window, once or no, and the command is never logged."""

from __future__ import annotations

import asyncio

import pytest

from core import background_tasks as bt
from core import vision_snapshot
from tests.test_background_tasks import approval_surface, core, until  # noqa: F401

COMMAND = "rm -rf 'C:/Users/ana/fotos viejas'"


def request(**fields):
    return bt.chat_approval({"run_id": "run_1", "request_id": "req-1", "command": COMMAND, "timeout_s": 300,
                             "description": "recursive delete", "choices": ["once", "session", "deny"], **fields})


@pytest.fixture(autouse=True)
def broker(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr(core.server, "_background_approvals", vision_snapshot.SnapshotBroker())


def _answer(core, confirmed, before=lambda: None):  # noqa: F811
    lan, face = approval_surface(core, host="192.168.1.20"), approval_surface(core)

    async def scenario():
        work = asyncio.create_task(core.server._ask_engine_approval(face, "borra la carpeta", request()))
        await until(lambda: face.sent)
        before()
        payload = face.sent[0]["payload"]
        reply = {"type": "background_approval_answer", "payload": {"request_id": payload["request_id"], "confirmed": confirmed}}
        await core.server._handle_face_message(lan, reply)  # another device cannot answer it
        assert not work.done() and lan.sent == []
        await core.server._handle_face_message(face, reply)
        return await asyncio.wait_for(work, 5), payload

    return asyncio.run(scenario())


@pytest.mark.parametrize("confirmed, choice, verdict", [(True, "once", "allow"), (False, "deny", "deny")])
def test_the_person_reads_the_command_and_decides(core, confirmed, choice, verdict):  # noqa: F811
    answered, payload = _answer(core, confirmed)
    assert answered == choice
    assert COMMAND in payload["message"] and "«borra la carpeta»" in payload["message"]
    assert (payload["confirm_label"], payload["cancel_label"], payload["tone"]) == ("Permitir una vez", "No", "danger")
    assert "segundo plano" not in payload["title"] + payload["message"]
    [entry] = [row for row in core.store.snapshot()["audit"] if row["kind"] == "terminal_approval"]
    assert entry["verdict"] == verdict and "rm -rf" not in entry["detail"]


def test_blocking_the_terminal_meanwhile_wins_over_a_yes(core):  # noqa: F811
    answered, _ = _answer(core, True, before=lambda: core.store.set_mode("terminal.execute", "deny"))
    assert answered == "deny"


def test_no_window_no_answer_or_a_command_too_long_to_read_is_no(core, monkeypatch):  # noqa: F811
    ask = lambda item: asyncio.run(core.server._ask_engine_approval(None, "", item))  # noqa: E731
    assert ask(request()) == "deny"
    face = approval_surface(core)
    assert ask(request(command="x" * (bt.COMMAND_CHARS + 1))) == "deny" and face.sent == []
    monkeypatch.setattr(bt, "approval_timeout", lambda item: 0.05)
    assert ask(request()) == "deny"
    assert [message["type"] for message in face.sent] == ["background_approval_request", "background_approval_cancel"]


@pytest.mark.parametrize("fields", [{"run_id": ""}, {"request_id": ""}, {"choices": ["deny"]}])
def test_an_approval_that_cannot_be_answered_is_not_asked(fields):
    assert request(**fields) is None
