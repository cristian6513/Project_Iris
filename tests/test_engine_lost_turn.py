"""The engine ends during a reply: said plainly, recorded, and the message is never sent again by IRIS."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from core import engine_supervisor
from core import hermes_bridge as bridge_module
from core.hermes_lost_turn import ENGINE_LOST, ENGINE_LOST_SPOKEN, LOST_TURN
from tests.test_hermes_session_transport import FakeHermes, make_bridge, recorded


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(bridge_module, "keep_unusable_tools_off", lambda profile=None: True)
    monkeypatch.setattr(engine_supervisor, "supervisor", None)


async def _engine(received: list[str]):
    """A real server that writes the start of a reply and then vanishes, like a killed engine."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        length = next((int(line.split(":")[1]) for line in head.splitlines() if line.lower().startswith("content-length")), 0)
        body = (await reader.readexactly(length)).decode() if length else ""
        path = head.split(" ")[1]
        if path.endswith("/chat/stream") or path == "/v1/chat/completions":
            received.append(json.loads(body)["message"] if path.endswith("/chat/stream") else "chat")
            start = recorded("locked_completed.sse", session_id="s1")[:200]
            writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\ntransfer-encoding: chunked\r\n\r\n"
                         + f"{len(start):x}\r\n".encode() + start + b"\r\n")
            await writer.drain()
            writer.transport.abort()
            return
        reply = json.dumps({"session": {"id": "s1"}}).encode()
        writer.write(b"HTTP/1.1 201 Created\r\ncontent-type: application/json\r\nconnection: close\r\ncontent-length: "
                     + str(len(reply)).encode() + b"\r\n\r\n" + reply)
        await writer.drain()
        writer.close()

    return await asyncio.start_server(serve, "127.0.0.1", 0)


@pytest.mark.parametrize("session_runtime", [True, False], ids=["session", "older engine"])
def test_an_engine_killed_halfway_is_said_and_the_message_is_not_repeated(tmp_path, session_runtime):
    received: list[str] = []
    outcomes = []

    async def go():
        server = await _engine(received)
        bridge = make_bridge(tmp_path, FakeHermes(), session_runtime=session_runtime)
        await bridge._client.aclose()
        port = server.sockets[0].getsockname()[1]
        bridge._client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}")
        bridge.on_model_turn = outcomes.append
        try:
            reply = await bridge.send_message("borra el archivo viejo")
            await asyncio.sleep(0.3)  # nothing else is sent afterwards
            return reply, bridge._is_available
        finally:
            await bridge._client.aclose()
            server.close()

    reply, available = asyncio.run(go())
    assert received == (["borra el archivo viejo"] if session_runtime else ["chat"])
    assert reply["texto_hablado"] == ENGINE_LOST_SPOKEN
    assert reply["_provider_error"] == {"kind": ENGINE_LOST, "raw": ""}
    assert available is False
    if session_runtime:
        assert outcomes and "engine_lost" in json.dumps(outcomes, default=str)
        assert "RemoteProtocol" not in json.dumps(outcomes, default=str)


def test_an_engine_that_is_not_running_never_got_the_message(tmp_path):
    bridge = make_bridge(tmp_path, FakeHermes())

    async def go():
        await bridge._client.aclose()
        server = await asyncio.start_server(lambda *_: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        bridge._client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}")
        try:
            return await bridge.send_message("hola")
        finally:
            await bridge._client.aclose()

    reply = asyncio.run(go())
    assert "a medias" not in reply["texto_hablado"]
    assert "motor de IA" in reply["texto_hablado"] and "Connect" not in reply["texto_hablado"]


def test_after_the_restart_the_held_conversation_still_offers_its_recovery(tmp_path):
    """The restarted engine refuses the next message (it lost a turn): the existing way out answers."""
    hermes = FakeHermes(stream_status=409, stream_error={"code": "unknown_execution", "message": "unresolved turn"})

    async def go():
        bridge = make_bridge(tmp_path, hermes)
        try:
            return await bridge.send_message("sigue")
        finally:
            await bridge._client.aclose()

    reply = asyncio.run(go())
    assert reply["_provider_error"]["kind"] == LOST_TURN
    assert len(hermes.bodies("/chat/stream")) == 1
