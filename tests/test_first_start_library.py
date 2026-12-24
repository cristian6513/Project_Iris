"""A profile's first start through the wizard, with the factory's whole animation library.

Other tests start with two of its clips (tests/conftest.py, _small_first_start).
"""
from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from core import runtime_descriptor
from core.factory_animation_inventory import FACTORY_CLIPS
from wizard import app as wizard

FACTORY = Path(__file__).resolve().parents[1] / "face" / "animations"


def _first_start(tmp_path: Path, monkeypatch) -> dict:
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    with TestClient(wizard.app):
        pass
    # The person's own library starts empty: the factory clips are read from the installation.
    assert json.loads((tmp_path / "iris/animations/manifest.json").read_text("utf-8"))["clips"] == {}
    return json.loads((tmp_path / "iris/migrations/animations-v1/journal.json").read_text("utf-8"))


def test_the_whole_shipped_library_is_backed_up_and_nothing_counts_as_changed(tmp_path, monkeypatch):
    # The library a release ships: the approved inventory, not the extra clips of a work folder.
    shipped = tmp_path / "face" / "animations"
    shipped.mkdir(parents=True)
    clips = {name: clip["filename"] for name, clip in FACTORY_CLIPS.items()}
    for filename in clips.values():
        shutil.copyfile(FACTORY / filename, shipped / filename)
    (shipped / "manifest.json").write_text(json.dumps({"clips": clips}), encoding="utf-8")
    runtime = dataclasses.replace(runtime_descriptor.get_runtime(), assets_root=shipped.parent)
    monkeypatch.setattr(runtime_descriptor, "get_runtime", lambda: runtime)

    journal = _first_start(tmp_path, monkeypatch)
    assert journal["phase"] == "complete"
    assert journal["classifications"] == dict.fromkeys(clips, "factory")
    assert journal["inventory"] == {clip["filename"]: clip["sha256"] for clip in FACTORY_CLIPS.values()}
    legacy = tmp_path / "iris/migrations/animations-v1/legacy"
    for filename in clips.values():
        assert (legacy / filename).read_bytes() == (FACTORY / filename).read_bytes()


def test_the_other_tests_run_the_same_first_start_on_two_clips(tmp_path, monkeypatch):
    journal = _first_start(tmp_path, monkeypatch)
    assert journal["phase"] == "complete"
    assert list(journal["classifications"].values()) == ["factory"] * 2
