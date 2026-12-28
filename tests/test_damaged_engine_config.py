"""Choosing the AI again never throws away a damaged engine configuration."""

from __future__ import annotations

import pytest
import yaml

from wizard import hermes_config

DAMAGED = {
    "open bracket": b"platforms:\n  telegram:\n    enabled: true\nbroken: [1\n",
    "cut": b"platforms:\n  telegram:\n    enabled: true\nmodel: {default",
    "not utf-8": b"platforms:\n  telegram: 1\n\xff\xfe\n",
    "a list": b"- one\n- two\n",
}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    assert hermes_config.get_config_yaml_path().parent == tmp_path  # never the real profile
    return tmp_path


def choose():
    hermes_config.write_hermes_config(llm_provider="opencode-go", llm_model="model-x", llm_api_key="made-up")


@pytest.mark.parametrize("raw", DAMAGED.values(), ids=DAMAGED)
def test_the_damaged_file_is_kept_whole_before_it_is_replaced(home, raw):
    (home / "config.yaml").write_bytes(raw)
    choose()
    assert [path.read_bytes() for path in home.glob("config-danado-*.yaml")] == [raw]
    assert yaml.safe_load((home / "config.yaml").read_text("utf-8"))["model"]["default"] == "model-x"
    choose()  # the new file is healthy: no second copy
    assert len(list(home.glob("config-danado-*.yaml"))) == 1


@pytest.mark.parametrize("raw", [None, b"", b"platforms:\n  telegram:\n    enabled: true\n"])
def test_a_healthy_empty_or_new_file_leaves_no_copy(home, raw):
    if raw is not None:
        (home / "config.yaml").write_bytes(raw)
    choose()
    assert not list(home.glob("config-danado-*"))
    if raw:
        assert yaml.safe_load((home / "config.yaml").read_text("utf-8"))["platforms"] == {"telegram": {"enabled": True}}


def test_without_a_copy_the_original_is_not_replaced(home, monkeypatch):
    raw = DAMAGED["cut"]
    (home / "config.yaml").write_bytes(raw)
    real = hermes_config.os.open
    monkeypatch.setattr(hermes_config.os, "open", lambda path, *rest, **options: (_ for _ in ()).throw(OSError("disk full"))
                        if "danado" in str(path) else real(path, *rest, **options))
    with pytest.raises(OSError):
        choose()
    assert (home / "config.yaml").read_bytes() == raw
