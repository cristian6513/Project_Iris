"""A damaged config.json is kept before anything writes over it, and told once without its contents."""

from __future__ import annotations

import json
import logging
import secrets

import pytest

from core import config_recovery
from core.config import IRISConfig, get_iris_home, set_profile_flag
from core.system_notices import SystemNoticeStore


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    folder = get_iris_home()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _damaged(extra: str = "") -> bytes:
    """A save cut half way, with a value that must never reach the log."""
    return ('{"assistant_name": "Luna", "fish_audio_api_key": "' + extra).encode()


@pytest.mark.parametrize("raw", [b"", b"\0" * 64, b"[]", b"null", b"\xff\xfe{", b'{"a": 1', b"[" * 200_000],
                         ids=["empty", "zeros", "list", "null", "utf16", "cut", "nested"])
def test_every_kind_of_damage_is_kept_byte_for_byte(home, raw):
    (home / "config.json").write_bytes(raw)
    IRISConfig.load()
    IRISConfig.load()
    kept = config_recovery.copies(home)
    assert [path.read_bytes() for path in kept] == [raw]
    assert (home / "config.json").read_bytes() == raw  # reading changes nothing


def test_the_first_save_keeps_the_copy_and_recovers(home, caplog):
    mark = secrets.token_hex(12)
    raw = _damaged(mark)
    (home / "config.json").write_bytes(raw)
    with caplog.at_level(logging.DEBUG):
        config = IRISConfig.load()
        config.assistant_name = "Nova"
        config.save()
        assert IRISConfig.load().assistant_name == "Nova"
    kept = config_recovery.copies(home)
    assert len(kept) == 1 and kept[0].read_bytes() == raw
    assert kept[0].name in caplog.text and mark not in caplog.text and "Luna" not in caplog.text
    assert not list(home.glob(".config-danado.*"))


def test_damage_after_the_load_loses_neither_the_settings_nor_the_file(home):
    config = IRISConfig.load()
    config.assistant_name = "Luna"
    config.save()
    running = IRISConfig.load()
    (home / "config.json").write_bytes(_damaged())
    running.language = "en"
    running.save()
    saved = json.loads((home / "config.json").read_text("utf-8"))
    assert saved["assistant_name"] == "Luna"
    assert len(config_recovery.copies(home)) == 1


def test_a_config_never_loaded_also_keeps_the_damaged_file(home):
    (home / "config.json").write_bytes(_damaged())
    IRISConfig().save()
    assert [path.read_bytes() for path in config_recovery.copies(home)] == [_damaged()]


def test_two_damages_are_two_copies(home):
    for raw in (b"{uno", b"{dos"):
        (home / "config.json").write_bytes(raw)
        IRISConfig.load()
    assert {path.read_bytes() for path in config_recovery.copies(home)} == {b"{uno", b"{dos"}


def test_nothing_is_written_when_the_copy_cannot_be_kept(home, monkeypatch):
    (home / "config.json").write_bytes(_damaged())

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(config_recovery.tempfile, "mkstemp", full)
    config = IRISConfig.load()  # IRIS still opens, with its defaults
    with pytest.raises(OSError):
        config.save()
    with pytest.raises(OSError):
        set_profile_flag("hermes_security_acknowledged", True)
    assert (home / "config.json").read_bytes() == _damaged()


def test_a_file_that_cannot_be_read_is_not_damaged_and_is_not_replaced(home, monkeypatch):
    path = home / "config.json"
    IRISConfig(assistant_name="Luna").save()
    before = path.read_bytes()
    real, blocked = type(path).read_bytes, [True]

    def read(self):
        if blocked[0] and self.name == "config.json":
            raise PermissionError(13, "in use")
        return real(self)

    monkeypatch.setattr(type(path), "read_bytes", read)
    config = IRISConfig.load()
    with pytest.raises(PermissionError):
        config.save()
    blocked[0] = False
    assert path.read_bytes() == before and config_recovery.copies(home) == []


def test_a_file_an_editor_is_still_saving_is_not_damage(home, monkeypatch):
    path = home / "config.json"
    path.write_bytes(b'{"assistant_name": ')
    monkeypatch.setattr(config_recovery.time, "sleep", lambda _s: path.write_text('{"assistant_name": "Luna"}', "utf-8"))
    assert IRISConfig.load().assistant_name == "Luna"
    assert config_recovery.copies(home) == []


def test_a_good_file_with_a_byte_order_mark_is_read(home):
    (home / "config.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"assistant_name": "Luna"}).encode())
    assert IRISConfig.load().assistant_name == "Luna"
    assert config_recovery.copies(home) == []


def test_no_file_and_other_files_are_not_damage(home):
    IRISConfig.load().save()
    (home / "config-danado-notas.json").write_text("mío", "utf-8")
    assert config_recovery.copies(home) == []
    config_recovery.tell(home)
    assert SystemNoticeStore().inbox_rows() == []


def test_the_bandeja_tells_each_copy_once(home):
    (home / "config.json").write_bytes(_damaged())
    IRISConfig.load()
    config_recovery.tell(home)
    config_recovery.tell(home)
    [notice] = SystemNoticeStore().inbox_rows()
    name = config_recovery.copies(home)[0].name
    assert name in notice["text"] and "Luna" not in json.dumps(notice)
    SystemNoticeStore().act(notice["id"], "read", expected_revision=notice["revision"])
    config_recovery.tell(home)
    assert [row["inbox_status"] for row in SystemNoticeStore().inbox_rows()] == ["read"]


def test_a_broken_notice_store_never_stops_iris(home):
    (home / "config.json").write_bytes(b"{")
    IRISConfig.load()
    (home / "system_notices.json").write_text("{", "utf-8")
    config_recovery.tell(home)
