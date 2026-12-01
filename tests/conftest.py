"""Shared test setup.

Core and the wizard refuse local voice engines a PC cannot run (core/voice_requirements.py).
Tests must not depend on the RAM, disk or GPU of the machine running them, so the
detected machine is a roomy one unless a test passes its own.
"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _roomy_machine(monkeypatch):
    from core import voice_requirements

    machine = voice_requirements.Machine(ram_gb=63.9, threads=16, gpu={"detected": False, "name": "",
                                         "acceleration": "cpu"}, free_disk_gb=500.0, available_ram_gb=48.0)
    monkeypatch.setattr(voice_requirements, "current_machine", lambda _home: machine)
    yield


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "real_nous_guest_default: run wizard.hermes_config.ensure_nous_guest_default for real")
    config.addinivalue_line(
        "markers", "real_stt_language_default: run wizard.hermes_config.ensure_stt_language_default for real")
    config.addinivalue_line(
        "markers", "real_app_references: let core.app_references write the iris-apps skill for real")
    config.addinivalue_line(
        "markers", "desktop_actions: offer Iris' desktop actions in local turns (core.desktop_actions)")


@pytest.fixture(autouse=True)
def _no_real_hermes_profile_write(request, monkeypatch):
    """Starting the gateway or Wake writes ``nous.guest`` to the Hermes profile (Hermes 0.23),
    and the voice runtime writes ``stt.language``. Every reconcile of installed apps writes the
    ``iris-apps`` skill (core.app_references).

    Tests do not isolate HERMES_HOME by default, so a test that reaches those starts would edit
    the profile of the PC running them. Only tests marked ``real_nous_guest_default``,
    ``real_stt_language_default`` or ``real_app_references`` (which set their own HERMES_HOME)
    run the real writer.
    """
    from core import app_references
    from wizard import hermes_config

    if request.node.get_closest_marker("real_nous_guest_default") is None:
        monkeypatch.setattr(hermes_config, "ensure_nous_guest_default", lambda: "absent")
    if request.node.get_closest_marker("real_stt_language_default") is None:
        monkeypatch.setattr(hermes_config, "ensure_stt_language_default", lambda language: "absent")
    if request.node.get_closest_marker("real_app_references") is None:
        monkeypatch.setattr(app_references, "write_references",
                            lambda home, files: {"ok": False, "status": "unavailable", "detail": "pruebas"})
    yield


@pytest.fixture(autouse=True)
def _desktop_actions_off(request, monkeypatch):
    """Local turns offer desktop actions only on Windows (core.desktop_actions). Other tests must
    see the same turns on every system, and must never press a media key or touch a window of
    the PC running them, so the offer is off unless a test is marked ``desktop_actions`` (those
    tests replace the Win32 calls with fakes, or check the real list read-only)."""
    from core import desktop_control

    if request.node.get_closest_marker("desktop_actions") is None:
        monkeypatch.setattr(desktop_control, "AVAILABLE", False)
    yield
