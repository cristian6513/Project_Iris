"""The voice Windows already has: offered when the online one is silent, chosen only by the person."""

from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import core.websocket_server as ws
from core import windows_voice
from core.config import IRISConfig
from core.tts import TextToSpeech

WAV = b"RIFF\x24\x00\x00\x00WAVEdata"
LOCAL, PHONE = ("127.0.0.1", 51000), ("192.168.1.25", 51000)


@pytest.fixture
def engine(monkeypatch):
    """Windows PowerShell replaced: what it was asked, and the answer the test sets."""
    seen = SimpleNamespace(calls=[], reply={"voice": "Voz de prueba", "audio": base64.b64encode(WAV).decode()}, code=0)

    def run(args, **options):
        seen.calls.append((args, options))
        if isinstance(seen.reply, Exception):
            raise seen.reply
        return SimpleNamespace(returncode=seen.code, stdout=json.dumps(seen.reply).encode(), stderr=b"")

    monkeypatch.setattr(windows_voice, "_powershell", lambda: Path("C:/Windows/powershell.exe"))
    monkeypatch.setattr(windows_voice.subprocess, "run", run)
    return seen


@pytest.fixture
def profile(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    IRISConfig(tts_provider="edge-tts", tts_allow_remote_fallback=True, assistant_name="Conservar").save()
    return IRISConfig


def test_the_text_never_reaches_the_command_line(engine):
    assert windows_voice.speak("Una frase privada", "es-MX") == (WAV, "Voz de prueba")
    (args, options), = engine.calls
    assert not any("privada" in part for part in args)
    assert json.loads(options["input"]) == {"text": "Una frase privada", "language": "es"}


@pytest.mark.parametrize("reply, code, expected", [
    ({"error": "no_voice"}, 0, "Windows no tiene una voz en japonés"),
    ({"voice": "x", "audio": ""}, 0, windows_voice.FAILED),
    ({"voice": "x", "audio": "no es base64"}, 0, windows_voice.FAILED),
    ({}, 1, windows_voice.FAILED),
    (subprocess.TimeoutExpired("powershell", 1), 0, windows_voice.FAILED),
    (OSError("sin permiso"), 0, windows_voice.FAILED),
], ids=["no-voice", "empty", "garbage", "exit-code", "timeout", "blocked"])
def test_every_failure_is_a_sentence_for_the_person(engine, reply, code, expected):
    engine.reply, engine.code = reply, code
    with pytest.raises(windows_voice.WindowsVoiceError) as failure:
        windows_voice.speak("Hola", "ja")
    assert str(failure.value).startswith(expected)
    assert "sin permiso" not in str(failure.value)


def test_outside_windows_it_says_so(monkeypatch):
    monkeypatch.setattr(windows_voice, "_powershell", lambda: None)
    assert windows_voice.supported() is False
    with pytest.raises(windows_voice.WindowsVoiceError, match="solo funciona en Windows"):
        windows_voice.speak("Hola")


@pytest.mark.asyncio
async def test_iris_speaks_with_it_and_repeats_its_reason(engine):
    tts = TextToSpeech(IRISConfig(tts_provider="windows"))
    await tts.initialize()
    audio, _ = await tts.speak("Hola")
    assert audio == WAV
    engine.reply = {"error": "no_voice"}
    audio, _ = await tts.speak("Hola otra vez")
    assert audio == b"FALLBACK_FAILED"
    assert "no tiene una voz en" in tts.last_failure
    assert tts.offers_windows_voice is False  # it is the one that failed


def core(peer=LOCAL, **headers):
    return TestClient(ws.app, base_url="http://127.0.0.1:8765", client=peer, headers=headers)


def test_one_click_checks_the_voice_and_then_saves_it(engine, profile):
    reply = core().post("/api/voice/windows")
    assert reply.status_code == 200 and "sin internet" in reply.json()["message"]
    saved = profile.load()
    assert (saved.tts_provider, saved.tts_allow_remote_fallback, saved.assistant_name) == ("windows", False, "Conservar")


def test_a_voice_that_cannot_speak_is_not_saved(engine, profile):
    engine.reply = {"error": "no_voice"}
    reply = core().post("/api/voice/windows")
    assert reply.status_code == 409 and "Windows no tiene una voz" in reply.json()["message"]
    assert profile.load().tts_provider == "edge-tts"


def test_only_this_pc_changes_the_voice(engine, profile):
    assert core(PHONE).post("/api/voice/windows").status_code in {401, 403}
    assert core(**{"Sec-Fetch-Site": "cross-site"}).post("/api/voice/windows").status_code == 403
    assert engine.calls == [] and profile.load().tts_provider == "edge-tts"
