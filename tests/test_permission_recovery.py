"""What the person blocked stays blocked when capability_permissions.json is damaged or cannot be read."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

from core import permission_recovery
from core.capability_permissions import (
    CAPABILITY_DEFINITIONS,
    DEFAULT_POLICIES,
    CapabilityPermissionStore,
    capability_modes,
)
from core.permission_recovery import PermissionsUnavailable
from core.system_notices import FILE_NAME, SystemNoticeStore

BLOCKED = "files.read"  # «Permitir» from the factory: the one that came back on its own
SECTION = next(row["category"] for row in CAPABILITY_DEFINITIONS if row["id"] == "player.control")


@pytest.fixture(autouse=True)
def _fresh_process(monkeypatch):
    monkeypatch.setattr(permission_recovery, "_busy_until", {})
    monkeypatch.setattr(permission_recovery, "_untold", {})
    monkeypatch.setattr(CapabilityPermissionStore, "_protected", set())


@pytest.fixture
def path(tmp_path):
    file = tmp_path / "capability_permissions.json"
    store = CapabilityPermissionStore(file)
    store.set_mode(BLOCKED, "deny")
    store.set_mode("google.read", "allow")
    return file


def _modes(path):
    return {row["id"]: row["mode"] for row in CapabilityPermissionStore(path).snapshot()["capabilities"]}


def _damaged(path):
    return sorted(path.parent.glob("capability_permissions-danado-*.json"))


def _notices(path):
    file = path.parent / FILE_NAME
    return [row for row in SystemNoticeStore(file).inbox_rows()
            if row["kind"] == permission_recovery.NOTICE_KIND] if file.exists() else []


DAMAGE = {
    "empty": lambda raw: b"",
    "zeros": lambda raw: bytes(len(raw)),
    "cut": lambda raw: raw[:len(raw) // 2],
    "not text": lambda raw: b"\xff\xfe\x00\x81" + raw,
    "a list": lambda raw: b"[]",
    "a word": lambda raw: b'"permisos"',
    "nothing": lambda raw: b"null",
    "no choices": lambda raw: b"{}",
    "choices of another kind": lambda raw: b'{"policies": [1, 2]}',
}


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE)
def test_a_damaged_file_never_allows_what_was_blocked(path, damage):
    before, raw = _modes(path), damage(path.read_bytes())
    path.write_bytes(raw)
    assert _modes(path) == before and before[BLOCKED] == "deny"
    assert [file.read_bytes() for file in _damaged(path)] == [raw]  # kept as it was
    assert json.loads(path.read_text(encoding="utf-8"))["policies"][BLOCKED]["mode"] == "deny"
    store = CapabilityPermissionStore(path)
    store.record_event(kind="evaluation", capability=BLOCKED, verdict="deny")
    assert _modes(path) == before and len(_damaged(path)) == 1  # once
    (notice,) = _notices(path)
    assert "sigue bloqueado" in notice["text"] and _damaged(path)[0].name in notice["text"]
    assert store.snapshot()["notice"] == ""  # nothing for the person to do


@pytest.mark.parametrize("first", ["record_event", "set_mode", "set_section", "remember", "clear_audit"])
def test_the_first_write_after_the_damage_keeps_the_choices(path, first):
    path.write_bytes(bytes(400))
    store = CapabilityPermissionStore(path)
    {"record_event": lambda: store.record_event(kind="evaluation", capability=BLOCKED),
     "set_mode": lambda: store.set_mode("memory.persist", "deny"),
     "set_section": lambda: store.set_section(SECTION, "ask"),
     "remember": lambda: store.set_mode_if_unchanged("player.control", "allow", expected=("ask", "")),
     "clear_audit": store.clear_audit}[first]()
    assert _modes(path)[BLOCKED] == "deny"


def test_a_folder_with_its_name_is_moved_aside(path):
    before = _modes(path)
    path.unlink()
    path.mkdir()
    (path / "algo.txt").write_text("de la persona", encoding="utf-8")
    assert _modes(path) == before and path.is_file()
    assert (_damaged(path)[0] / "algo.txt").read_text(encoding="utf-8") == "de la persona"


def test_a_lost_file_comes_back_from_the_copy(path):
    before = _modes(path)
    path.unlink()
    assert _modes(path) == before and path.is_file() and not _damaged(path)
    (notice,) = _notices(path)
    assert "archivo dañado" not in notice["text"]


def test_a_new_profile_has_the_factory_values_and_no_notice(tmp_path):
    path = tmp_path / "capability_permissions.json"
    assert _modes(path) == DEFAULT_POLICIES
    assert not _notices(path) and not list(tmp_path.glob("*.json"))


@pytest.mark.parametrize("copy", ["missing", "damaged too"])
def test_without_a_good_copy_iris_asks_or_blocks_until_the_person_chooses(path, copy):
    permission_recovery.copy_of(path).unlink() if copy == "missing" else (
        permission_recovery.copy_of(path).write_bytes(bytes(50)))
    path.write_bytes(b"{")
    modes = _modes(path)
    for item in CAPABILITY_DEFINITIONS:
        offered = capability_modes(item["id"])
        if offered:
            assert modes[item["id"]] == ("ask" if "ask" in offered else "deny"), item["id"]
    (notice,) = _notices(path)
    assert notice["title"] == "Revisa tus permisos"
    store = CapabilityPermissionStore(path)
    store.record_event(kind="evaluation", capability=BLOCKED)
    assert store.snapshot()["notice"] == permission_recovery.REVIEW  # still there after other events
    assert store.set_mode(BLOCKED, "allow")["notice"] == "" and _modes(path)[BLOCKED] == "allow"


def test_balanced_brings_the_factory_values_back(path):
    permission_recovery.copy_of(path).unlink()
    path.write_bytes(b"")
    snapshot = CapabilityPermissionStore(path).apply_preset("balanced")
    assert snapshot["notice"] == "" and _modes(path) == DEFAULT_POLICIES


def test_a_profile_from_before_the_copy_gets_one_when_it_is_read(path):
    permission_recovery.copy_of(path).unlink()
    CapabilityPermissionStore._protected.clear()  # IRIS opens again
    _modes(path)
    saved = json.loads(permission_recovery.copy_of(path).read_text(encoding="utf-8"))
    assert saved["policies"][BLOCKED]["mode"] == "deny" and saved["audit"] == []


def test_the_copy_follows_each_choice_and_not_each_event(path):
    store, copy = CapabilityPermissionStore(path), permission_recovery.copy_of(path)
    store.set_mode("memory.persist", "deny")
    assert json.loads(copy.read_text(encoding="utf-8"))["policies"]["memory.persist"]["mode"] == "deny"
    stamp = copy.stat().st_mtime_ns
    store.record_event(kind="evaluation", capability=BLOCKED)
    assert copy.stat().st_mtime_ns == stamp


def test_notepad_marks_are_not_damage(path):
    before = _modes(path)
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert _modes(path) == before and not _damaged(path)


def _hold(monkeypatch, path, times):
    """Another program holds the file for the first ``times`` reads."""
    real, left = Path.read_bytes, [times]

    def read_bytes(self):
        if self == path and left[0]:
            left[0] -= 1
            raise PermissionError(13, "in use", str(self))
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return left


def test_a_file_held_for_a_moment_is_read_again(path, monkeypatch):
    before = _modes(path)
    _hold(monkeypatch, path, 2)
    assert _modes(path) == before and not _notices(path)


def test_nothing_is_written_over_a_file_that_cannot_be_read(path, monkeypatch):
    before, raw = _modes(path), path.read_bytes()
    left = _hold(monkeypatch, path, 10_000)
    store = CapabilityPermissionStore(path)
    assert _modes(path) == before  # the last good copy answers
    assert store.snapshot()["notice"] == permission_recovery.UNREADABLE
    store.record_event(kind="evaluation", capability=BLOCKED)
    assert store.set_mode_if_unchanged("player.control", "allow", expected=("ask", "")) is False
    for change in (lambda: store.set_mode(BLOCKED, "allow"), lambda: store.set_section(SECTION, "allow"),
                   lambda: store.apply_preset("collaborative"), store.clear_audit):
        with pytest.raises(PermissionsUnavailable, match="vuelve a intentarlo"):
            change()
    left[0] = 0
    assert path.read_bytes() == raw and not _damaged(path) and not _notices(path)


def test_a_held_file_without_a_copy_answers_with_caution(path, monkeypatch):
    permission_recovery.copy_of(path).unlink()
    _hold(monkeypatch, path, 10_000)
    store = CapabilityPermissionStore(path)
    assert store.evaluate(BLOCKED)["verdict"] == "deny" and store.evaluate("player.control")["verdict"] == "ask"


def test_waiting_for_a_held_file_happens_once_not_at_every_question(path, monkeypatch):
    _hold(monkeypatch, path, 10_000)
    store, start = CapabilityPermissionStore(path), time.perf_counter()
    store.evaluate(BLOCKED)
    first, start = time.perf_counter() - start, time.perf_counter()
    for _ in range(10):
        store.evaluate(BLOCKED)
    assert first >= 0.25 and time.perf_counter() - start < first


def test_a_healthy_file_never_waits(path, monkeypatch):
    monkeypatch.setattr(permission_recovery.time, "sleep", lambda _s: pytest.fail("a permission waited"))
    store = CapabilityPermissionStore(path)
    assert store.evaluate(BLOCKED)["verdict"] == "deny"
    store.record_event(kind="evaluation", capability=BLOCKED)


def test_a_full_disk_leaves_the_damaged_file_and_the_choices(path, monkeypatch):
    before = _modes(path)
    path.write_bytes(b"{")

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(permission_recovery, "write", full)
    assert _modes(path) == before and path.read_bytes() == b"{"
    monkeypatch.undo()
    permission_recovery._busy_until.clear()
    assert _modes(path) == before and len(_damaged(path)) == 1 and len(_notices(path)) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows locks files")
def test_a_file_really_locked_by_another_program(path):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    raw = path.read_bytes()
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)  # nobody else may open it
    assert handle not in (None, wintypes.HANDLE(-1).value)
    try:
        store = CapabilityPermissionStore(path)
        assert store.evaluate(BLOCKED)["verdict"] == "deny"
        with pytest.raises(PermissionsUnavailable):
            store.set_mode(BLOCKED, "allow")
        store.record_event(kind="evaluation", capability=BLOCKED)
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))
    assert path.read_bytes() == raw
    permission_recovery._busy_until.clear()
    assert store.set_mode(BLOCKED, "allow")["notice"] == ""


def test_the_api_says_it_in_words(path, monkeypatch):
    from fastapi.testclient import TestClient

    from core import websocket_server as server

    monkeypatch.setattr(server, "_capability_store", CapabilityPermissionStore(path))
    _hold(monkeypatch, path, 10_000)
    client = TestClient(server.app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000))
    for door, body in (("policy", {"capability": BLOCKED, "mode": "allow"}), ("preset", {"preset": "balanced"}),
                       ("section", {"section": SECTION, "mode": "ask"}), ("audit/clear", {})):
        answer = client.post(f"/api/capability-center/{door}", json={**body, "confirm": True},
                             headers={"Origin": "http://127.0.0.1:8765"})
        assert (answer.status_code, answer.json()["detail"]) == (503, permission_recovery.UNREADABLE), door


def test_no_temporary_files_are_left(path):
    path.write_bytes(b"")
    _modes(path)
    assert not [name for name in os.listdir(path.parent) if name.endswith(".tmp")]
