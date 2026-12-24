"""«Tu servicio de IA está fallando…» while the engine tries again, not half a minute later (N05)."""

from __future__ import annotations

import asyncio

import pytest

from core import ai_retries
from core.ai_retries import FAILING, UNREACHABLE
from tests.test_hermes_session_transport import FakeHermes, make_bridge, run

SESSION = "IRIS-iris-20261223-ebecefaf"
HEAD = "2026-12-23 19:18:23,727 WARNING [{}] agent.conversation_loop: "
# As the engine wrote them (2026-12-23).
FAILED = HEAD + ("API call failed (attempt 1/3) error_type={} thread=hermes-gateway_1:19524 provider=custom "
                 "base_url=http://127.0.0.1:8974/v1 model=modelo-de-prueba summary=HTTP 503: fallo de prueba 503\n")
AGAIN = HEAD + "Retrying API call in 5.275991916902833s (attempt 1/3) thread=hermes-gateway_1:19524 provider=custom\n"
LATER = HEAD + "Provider unavailable (overloaded) — auto-recovery cycle 1/1, retrying in 16s thread=hermes-gateway_1\n"
GAVE_UP = HEAD.replace("WARNING", "ERROR") + "API call failed after 3 retries. HTTP 503: fallo de prueba 503\n"


async def told(log, start, *pieces, wait=0.12):
    said = []

    async def tell(message):
        said.append(message)

    task = asyncio.create_task(ai_retries.follow(SESSION, log, start, tell, every=0.02))
    for piece in pieces:
        with log.open("ab") as handle:
            handle.write(piece.encode("utf-8"))
        await asyncio.sleep(wait)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    return said


@pytest.mark.asyncio
@pytest.mark.parametrize("error,message", [
    ("InternalServerError", FAILING), ("RateLimitError", FAILING),
    ("APIConnectionError", UNREACHABLE), ("APITimeoutError", UNREACHABLE), ("ReadTimeout", UNREACHABLE),
])
async def test_each_new_attempt_is_told_with_its_kind_of_failure(tmp_path, error, message):
    log = tmp_path / "errors.log"
    log.write_text("")
    said = await told(log, 0, FAILED.format(SESSION, error) + AGAIN.format(SESSION), LATER.format(SESSION))
    assert said == [message, message]


@pytest.mark.asyncio
async def test_only_this_conversation_and_only_from_now_on(tmp_path):
    log = tmp_path / "errors.log"
    log.write_text(FAILED.format(SESSION, "InternalServerError") + AGAIN.format(SESSION), "utf-8")
    other = FAILED.format("otra-sesion", "InternalServerError") + AGAIN.format("otra-sesion")
    assert await told(log, ai_retries.size(log), other) == []


@pytest.mark.asyncio
async def test_a_failure_the_engine_does_not_try_again_says_nothing(tmp_path):
    log = tmp_path / "errors.log"
    log.write_text("")
    assert await told(log, 0, FAILED.format(SESSION, "AuthenticationError") + GAVE_UP.format(SESSION)) == []


@pytest.mark.asyncio
async def test_a_line_written_in_two_halves_and_a_new_file_are_read_well(tmp_path):
    log = tmp_path / "errors.log"
    log.write_text("x" * 5000 + "\n")
    line = FAILED.format(SESSION, "InternalServerError") + AGAIN.format(SESSION)
    assert await told(log, ai_retries.size(log), line[:-40], line[-40:]) == [FAILING]
    log.write_text("")  # the engine began a new file
    assert await told(log, 5001, line) == [FAILING]


@pytest.mark.asyncio
async def test_without_that_log_nothing_happens(tmp_path):
    said = []
    task = asyncio.create_task(ai_retries.follow(SESSION, tmp_path / "no" / "errors.log", 0, said.append, every=0.01))
    await asyncio.sleep(0.05)
    assert not task.done() and said == []
    task.cancel()


@pytest.mark.parametrize("local", [True, False])
def test_the_turn_tells_it_while_it_runs_and_only_for_this_pc_s_engine(tmp_path, monkeypatch, local):
    home = tmp_path / "hermes"
    (home / "logs").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr("core.hermes_bridge.keep_unusable_tools_off", lambda _profile=None: True)
    hermes = FakeHermes("locked_completed.sse")
    bridge = make_bridge(tmp_path, hermes, local=local)
    said = []

    async def tell(message):
        said.append(message)

    bridge.on_ai_retry = tell
    prepare = bridge._prepare_turn_tools

    async def slow(turn):  # the AI fails while the turn runs
        await asyncio.sleep(0.1)
        with (home / "logs" / "errors.log").open("a", encoding="utf-8") as handle:
            handle.write(FAILED.format(turn["session_id"], "InternalServerError") + AGAIN.format(turn["session_id"]))
        await asyncio.sleep(0.7)
        return await prepare(turn)

    bridge._prepare_turn_tools = slow
    reply = run(bridge)
    assert reply["texto_hablado"] and said == ([FAILING] if local else [])
