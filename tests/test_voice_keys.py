"""The hosted voices' keys in config.json: protected by Windows, never lost, never logged (audit 2026-12-20)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core import config as config_module, iris_install, voice_keys
from core.config import IRISConfig, get_iris_home, protect_saved_voice_keys, set_profile_flag
from core.identity_profiles import export_profile_document
from core.tts import TextToSpeech
from core.windows_dpapi import ProtectionError

FAKE_MARK = b"sealed:"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Real DPAPI on Windows; elsewhere a stand-in, so that the rules run on every system."""
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.setattr(voice_keys, "_told", set())
    if os.name != "nt":
        def crypt(data, *, protect, entropy, description=""):
            mark = FAKE_MARK + entropy
            if protect:
                return mark + data[::-1]
            if not data.startswith(mark):
                raise ProtectionError("wrong user")
            return data[len(mark):][::-1]

        monkeypatch.setattr(voice_keys, "AVAILABLE", True)
        monkeypatch.setattr(voice_keys, "crypt", crypt)
    folder = get_iris_home()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture
def keys():
    return {field: secrets.token_hex(16) for field in voice_keys.FIELDS}


def write(home, **fields) -> bytes:
    raw = json.dumps({"assistant_name": "Luna", "tts_provider": "edge-tts", **fields}, indent=2).encode()
    (home / "config.json").write_bytes(raw)
    return raw


def saved(home) -> dict:
    return json.loads((home / "config.json").read_text("utf-8"))


def in_use() -> dict:
    config = IRISConfig.load()
    return {field: getattr(config, field) for field in voice_keys.FIELDS}


def assert_protected(home, keys) -> None:
    raw = (home / "config.json").read_text("utf-8")
    assert not any(key in raw for key in keys.values())
    assert all(saved(home)[field].startswith(voice_keys.PREFIX) for field in keys)


def broken(*_args, **_kwargs):
    raise ProtectionError("Windows says no")


def test_a_saved_key_is_protected_in_the_file_and_plain_in_memory(home, keys):
    config = IRISConfig.load()
    for field, key in keys.items():
        setattr(config, field, key)
    config.save()
    assert_protected(home, keys)
    assert in_use() == keys and all(getattr(config, field) == key for field, key in keys.items())


def test_the_keys_of_an_earlier_version_are_protected_once(home, keys):
    write(home, **keys, whisper_api_key="", unknown_setting=[1])
    before = saved(home)
    assert in_use() == keys  # they work before anything changes the file
    protect_saved_voice_keys()
    assert_protected(home, keys)
    assert in_use() == keys
    others = {name: value for name, value in before.items() if name not in keys}
    assert {name: value for name, value in saved(home).items() if name not in keys} == others
    once = (home / "config.json").read_bytes()
    protect_saved_voice_keys()
    assert (home / "config.json").read_bytes() == once
    assert [path.name for path in home.iterdir() if path.suffix == ".tmp"] == []


def test_saving_anything_else_also_protects_what_was_plain(home, keys):
    write(home, **keys)
    config = IRISConfig.load()
    config.assistant_name = "Nova"
    config.save()
    assert_protected(home, keys)
    assert in_use() == keys and saved(home)["assistant_name"] == "Nova"


def test_a_failed_migration_changes_nothing_and_the_keys_keep_working(home, keys, monkeypatch, caplog):
    raw = write(home, **keys)

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    def wrong(data, *, protect, entropy, description=""):
        return data[::-1] if protect else b"another key"

    failures = [(voice_keys, "crypt", broken), (voice_keys, "crypt", wrong), (config_module.os, "replace", full),
                (config_module.tempfile, "NamedTemporaryFile", full), (config_module, "read_config", full)]
    with caplog.at_level(logging.DEBUG):
        for target, name, fake in failures:
            with monkeypatch.context() as patch:
                patch.setattr(target, name, fake)
                protect_saved_voice_keys()  # never raises: Core goes on starting
            assert (home / "config.json").read_bytes() == raw, name
            assert in_use() == keys
    assert not any(key in caplog.text for key in keys.values())
    assert {path.name for path in home.iterdir()} <= {"config.json", "config.lock"}
    protect_saved_voice_keys()  # the next start does it
    assert_protected(home, keys)


def test_a_key_typed_while_windows_cannot_protect_is_still_saved(home, monkeypatch, caplog):
    write(home)
    key = secrets.token_hex(16)
    with monkeypatch.context() as patch, caplog.at_level(logging.DEBUG):
        patch.setattr(voice_keys, "crypt", broken)
        config = IRISConfig.load()
        config.fish_audio_api_key = key
        config.save()
    assert saved(home)["fish_audio_api_key"] == key and in_use()["fish_audio_api_key"] == key
    assert "fish_audio_api_key" in caplog.text and key not in caplog.text


def test_without_windows_the_key_stays_as_it_was(home, monkeypatch, keys):
    raw = write(home, **keys)
    monkeypatch.setattr(voice_keys, "AVAILABLE", False)
    protect_saved_voice_keys()
    assert (home / "config.json").read_bytes() == raw and in_use() == keys


def test_a_key_this_user_cannot_open_reads_as_missing_and_its_bytes_stay(home, keys, monkeypatch, caplog):
    """The profile was copied to another computer, or belongs to another Windows user."""
    write(home, **keys)
    protect_saved_voice_keys()
    before = {field: saved(home)[field] for field in keys}
    with monkeypatch.context() as patch, caplog.at_level(logging.DEBUG):
        patch.setattr(voice_keys, "crypt", broken)
        assert set(in_use().values()) == {""}
        assert set(in_use().values()) == {""}
        config = IRISConfig.load()
        config.assistant_name = "Nova"
        config.save()
        set_profile_flag("hermes_security_acknowledged", True)
        protect_saved_voice_keys()
        assert {field: saved(home)[field] for field in keys} == before
    assert caplog.text.count("fish_audio_api_key") == 1, "one line per process, not one per read"
    assert not any(value in caplog.text for value in (*keys.values(), *before.values()))
    assert in_use() == keys, "back with its own user, they open again"


def test_pasting_a_new_key_replaces_the_one_that_does_not_open(home):
    write(home, fish_audio_api_key=voice_keys.PREFIX + "bm90IG91cnM=")
    config = IRISConfig.load()
    assert config.fish_audio_api_key == ""
    config.fish_audio_api_key = key = secrets.token_hex(16)
    config.save()
    assert_protected(home, {"fish_audio_api_key": key})
    assert in_use()["fish_audio_api_key"] == key


@pytest.mark.parametrize("value", ["dpapi:v1:", "dpapi:v1:***", "dpapi:v1:ñ", "dpapi:v1:AAAA"])
def test_a_hand_edited_value_never_breaks_the_settings(home, value):
    write(home, minimax_api_key=value)
    config = IRISConfig.load()
    assert config.minimax_api_key == "" and config.assistant_name == "Luna"


def test_a_protected_key_opens_only_in_its_own_field(home, keys):
    write(home, **keys)
    protect_saved_voice_keys()
    write(home, fish_audio_api_key=saved(home)["elevenlabs_api_key"])
    assert in_use()["fish_audio_api_key"] == ""


def test_no_surface_hands_out_the_key_or_its_protected_form(home, keys):
    from wizard.app import app

    write(home, **keys)
    protect_saved_voice_keys()
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as api:
        page = api.get("/api/current-config")
    assert page.status_code == 200 and page.json()["has_fish_audio_api_key"] is True
    exported = json.dumps(export_profile_document(IRISConfig.load()))
    for text in (page.text, exported):
        assert voice_keys.PREFIX not in text and not any(key in text for key in keys.values())


def test_core_reads_the_protected_key_and_the_migration_does_not_restart_the_voice(home, keys):
    write(home, **keys)

    async def scenario():
        tts = TextToSpeech(IRISConfig.load())
        tts._provider = provider = object()
        rebuilt = []
        tts._use_saved_voice = lambda config: rebuilt.append(config)
        protect_saved_voice_keys()
        await tts._follow_saved_voice()
        assert tts._provider is provider and rebuilt == []
        assert tts._read_saved_config().elevenlabs_api_key == keys["elevenlabs_api_key"]

    asyncio.run(scenario())


def test_an_update_on_trial_leaves_the_file_as_the_previous_version_knows_it(home, keys, monkeypatch):
    """If IRIS goes back by itself, the previous version cannot open a protected key."""
    raw = write(home, **keys)
    state = {"confirmed": False}
    monkeypatch.setattr(iris_install, "find_install", lambda: SimpleNamespace())
    monkeypatch.setattr(iris_install, "read_state", lambda _install: state)

    async def scenario():
        task = asyncio.create_task(voice_keys.protect_saved(poll_s=0.01))
        await asyncio.sleep(0.1)
        assert not task.done() and (home / "config.json").read_bytes() == raw
        state["confirmed"] = True
        await asyncio.wait_for(task, 10)

    asyncio.run(scenario())
    assert_protected(home, keys)
    assert in_use() == keys


def test_an_unreadable_installation_waits_for_the_next_start(home, keys, monkeypatch):
    raw = write(home, **keys)

    def unreadable(_install):
        raise iris_install.InstallError("synthetic")

    monkeypatch.setattr(iris_install, "find_install", lambda: SimpleNamespace())
    monkeypatch.setattr(iris_install, "read_state", unreadable)
    asyncio.run(voice_keys.protect_saved())
    assert (home / "config.json").read_bytes() == raw


def test_a_running_copy_without_installation_protects_at_once(home, keys, monkeypatch):
    write(home, **keys)
    monkeypatch.setattr(iris_install, "find_install", lambda: None)
    asyncio.run(voice_keys.protect_saved())
    assert_protected(home, keys)
