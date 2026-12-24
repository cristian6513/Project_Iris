"""One connection that fails while it enters never leaves IRIS deaf (seen 2026-12-22, WinError 64)."""

from __future__ import annotations

import ast
import asyncio
import logging
import socket
import struct
import sys
import time
from pathlib import Path

import pytest

from core import event_loop

ROOT = Path(__file__).resolve().parent.parent
windows = pytest.mark.skipif(sys.platform != "win32", reason="Only Windows' Proactor loop closes the listener")
RESET = struct.pack("hh", 1, 0)  # SO_LINGER 0: closing sends RST instead of a goodbye


class _Echo(asyncio.Protocol):
    def connection_made(self, transport):
        self.transport = transport

    def data_received(self, data):
        self.transport.write(data)
        self.transport.close()


def _lost() -> OSError:
    return OSError(22, "El nombre de red especificado ya no está disponible", None, 64)


async def _answers(port: int, seconds: float = 5) -> bool:
    try:
        async with asyncio.timeout(seconds):
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"hola")
            answer = await reader.read()
            writer.close()
            return answer == b"hola"
    except OSError:  # Refused, reset or too late.
        return False


def _failing_accepts(monkeypatch, failure, times: int | None):
    """The first ``times`` accepts fail (all when None). Returns the moment of every attempt."""
    real, attempts = asyncio.IocpProactor.accept, []

    def accept(self, listener):
        attempts.append(time.monotonic())
        if times is None or len(attempts) <= times:
            future = asyncio.get_running_loop().create_future()
            future.set_exception(failure())
            return future
        return real(self, listener)

    monkeypatch.setattr(asyncio.IocpProactor, "accept", accept)
    return attempts


async def _serve(protocol=_Echo):
    server = await asyncio.get_running_loop().create_server(protocol, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


@windows
def test_python_alone_goes_deaf_after_one_failed_accept(monkeypatch):
    """The defect itself. If Python fixes it one day this fails: core/event_loop.py can go."""
    _failing_accepts(monkeypatch, _lost, 1)

    async def check():
        asyncio.get_running_loop().set_exception_handler(lambda *_: None)
        _server, port = await _serve()
        await asyncio.sleep(0.05)
        return await _answers(port, 3)

    assert asyncio.run(check()) is False


@windows
@pytest.mark.parametrize("failures", [1, 3, 200])
def test_still_listens_after_failed_accepts(monkeypatch, caplog, failures):
    attempts = _failing_accepts(monkeypatch, _lost, failures)

    async def check():
        _server, port = await _serve()
        return await _answers(port) and await _answers(port)

    with caplog.at_level(logging.INFO):
        assert event_loop.run(check())
    assert len(attempts) > failures
    # One line for the run, no traceback per connection.
    assert [record.levelname for record in caplog.records] == ["INFO"]


@windows
def test_a_repeated_failure_waits_longer_each_time_and_can_be_stopped(monkeypatch, caplog):
    attempts = _failing_accepts(monkeypatch, lambda: OSError(22, "Sin memoria de red", None, 10055), None)
    monkeypatch.setattr(event_loop, "FAILURES_BEFORE_PAUSE", 10)

    async def check():
        server, _port = await _serve()
        await asyncio.sleep(1)
        server.close()
        await asyncio.sleep(0.05)
        stopped_at = len(attempts)
        await asyncio.sleep(1)
        return stopped_at == len(attempts)

    with caplog.at_level(logging.INFO):
        assert event_loop.run(check())
    # 0.05 + 0.1 + 0.2 + 0.4 s: five runs of ten in the first second, never a busy loop.
    assert len(attempts) <= 50
    pauses = [late - early for early, late in zip(attempts[9::10], attempts[10::10], strict=False)]
    assert len(pauses) >= 3 and pauses == sorted(pauses)
    assert "Sin memoria de red" in caplog.text and "WARNING" in caplog.text


@windows
def test_a_broken_listening_socket_is_still_reported(monkeypatch):
    attempts = _failing_accepts(monkeypatch, _lost, None)
    monkeypatch.setattr(event_loop, "_still_listening", lambda _listener: False)
    reported = []

    async def check():
        asyncio.get_running_loop().set_exception_handler(lambda _loop, context: reported.append(context))
        server, _port = await _serve()
        listener = server.sockets[0]
        await asyncio.sleep(0.1)
        return listener.fileno()

    assert event_loop.run(check()) == -1
    assert len(attempts) == 1
    assert [context["message"] for context in reported] == ["Accept failed on a socket"]


@windows
def test_knows_a_listening_socket_from_a_broken_one():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        assert not event_loop._still_listening(listener)
        listener.listen()
        assert event_loop._still_listening(listener)
    assert not event_loop._still_listening(listener)


@windows
def test_other_errors_are_still_reported():
    reported = []

    async def check():
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _loop, context: reported.append(context["message"]))
        loop.call_exception_handler({"message": "otro", "exception": OSError("otro")})
        loop.call_exception_handler({"message": "sin excepción"})

    event_loop.run(check())
    assert reported == ["otro", "sin excepción"]


@windows  # elsewhere event_loop.run is asyncio.run, and SO_LINGER is not two shorts
def test_survives_many_real_cut_connections(caplog):
    """Real RSTs: before the fix a handful of these already left the server deaf."""
    async def check():
        _server, port = await _serve()

        def cut(count: int) -> None:
            for index in range(count):
                with socket.socket() as client:
                    client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, RESET)
                    client.setblocking(False)
                    client.connect_ex(("127.0.0.1", port))
                    if index % 3 == 0:
                        time.sleep(0)

        await asyncio.gather(*(asyncio.to_thread(cut, 250) for _ in range(8)))
        return await _answers(port, 10)

    with caplog.at_level(logging.INFO):
        assert event_loop.run(check())
    assert "Traceback" not in caplog.text and "never retrieved" not in caplog.text


def test_stops_answering_and_leaves_no_task_when_the_server_stops():
    async def check():
        before = asyncio.all_tasks()
        server, port = await _serve()
        assert await _answers(port)
        server.close()
        await asyncio.sleep(0.05)
        assert asyncio.all_tasks() <= before
        return await _answers(port)

    assert event_loop.run(check()) is False


def test_runs_programs_like_the_usual_loop():
    async def check():
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-c", "print('hola')", stdout=asyncio.subprocess.PIPE)
        output, _ = await process.communicate()
        return output.strip()

    assert event_loop.run(check()) == b"hola"


def test_every_iris_server_uses_this_loop():
    """Core with Companion's listener, the desktop window and the setup wizard."""
    for name, starts in {"core/agent.py": 1, "core/desktop.py": 1, "wizard/app.py": 2}.items():
        calls = [ast.unparse(node.func) for node in ast.walk(ast.parse((ROOT / name).read_text("utf-8")))
                 if isinstance(node, ast.Call)]
        assert calls.count("run_event_loop") == starts, name
        assert not {"asyncio.run", "uvicorn.run", "server.run"} & set(calls), name
