"""The voice Windows already has: it speaks on this PC, without internet, an account or a download.

IRIS offers it with one click when the online voice (Microsoft Edge's) cannot speak; it never
switches to it by itself. Windows' own speech engine (System.Speech) writes a WAV file in memory
through Windows PowerShell, so nothing is installed and the text never leaves the PC: it travels
by standard input, not in the command line that other programs can see.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import subprocess
from pathlib import Path

logger = logging.getLogger("IRIS.windows_voice")

TIMEOUT_S = 45
_NO_WINDOW = 0x08000000
_LANGUAGES = {
    "es": "español", "en": "inglés", "pt": "portugués", "fr": "francés", "de": "alemán", "it": "italiano",
    "ja": "japonés", "ko": "coreano", "zh": "chino", "ru": "ruso",
}
UNAVAILABLE = "La voz de Windows solo funciona en Windows."
FAILED = "La voz de Windows no pudo hablar. Vuelve a intentarlo."

_SCRIPT = r"""
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.Encoding]::UTF8
$job=[Console]::In.ReadToEnd()|ConvertFrom-Json
Add-Type -AssemblyName System.Speech
$voice=New-Object System.Speech.Synthesis.SpeechSynthesizer
$all=@($voice.GetInstalledVoices()|Where-Object{$_.Enabled}|ForEach-Object{$_.VoiceInfo})
$pick=$all|Where-Object{$_.Culture.TwoLetterISOLanguageName -eq $job.language}|Select-Object -First 1
if(-not $pick){[Console]::Out.Write('{"error":"no_voice"}');exit 0}
$voice.SelectVoice($pick.Name)
$memory=New-Object IO.MemoryStream
$voice.SetOutputToWaveStream($memory)
$voice.Speak([string]$job.text)
$voice.SetOutputToNull()
[Console]::Out.Write((@{voice=$pick.Name;audio=[Convert]::ToBase64String($memory.ToArray())}|ConvertTo-Json -Compress))
"""


class WindowsVoiceError(Exception):
    """Its text is a sentence for the person."""


def _powershell() -> Path | None:
    """Windows' own copy, by its full path: never one found in PATH."""
    if os.name != "nt":
        return None
    path = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return path if path.is_file() else None


def supported() -> bool:
    return _powershell() is not None


def speak(text: str, language: str = "es") -> tuple[bytes, str]:
    """The phrase as WAV bytes and the name of the voice that said it. Blocks: call it in a thread."""
    program = _powershell()
    if program is None:
        raise WindowsVoiceError(UNAVAILABLE)
    language = (language or "es").strip().lower()[:2]
    try:
        done = subprocess.run(
            [str(program), "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            input=json.dumps({"text": text, "language": language}).encode("utf-8"),
            capture_output=True, timeout=TIMEOUT_S, creationflags=_NO_WINDOW,
        )
        reply = json.loads(done.stdout.decode("utf-8")) if done.returncode == 0 else {}
        audio = base64.b64decode(reply.get("audio") or "", validate=True)
    except (OSError, ValueError, binascii.Error, subprocess.SubprocessError) as exc:
        logger.error("Windows voice failed: %s", type(exc).__name__)
        raise WindowsVoiceError(FAILED) from exc
    if reply.get("error") == "no_voice":
        raise WindowsVoiceError(
            f"Windows no tiene una voz en {_LANGUAGES.get(language, 'tu idioma')}. Puedes añadirla en Configuración de "
            "Windows › Hora e idioma › Voz, o elegir otra voz para Iris.")
    if not audio.startswith(b"RIFF"):
        logger.error("Windows voice gave no audio (exit code %s).", done.returncode)
        raise WindowsVoiceError(FAILED)
    return audio, str(reply.get("voice") or "")
