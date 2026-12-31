"""The AI engine loads at start what its first message needs (0.9.19, 2026-12-31).

On a new PC the first message waited 88 s before the AI was even asked: Hermes 1.0.0 imports the
agent's modules and the OpenAI SDK inside the first turn, and there none of them was compiled yet.
The IRIS patch preload-first-turn-at-start (scripts/runtime_sources.json) does it in the background
once the engine is up, as Hermes 1.1.0 does. These tests run the patched code from the pinned source
archive; they skip when it is not in the local runtime cache (IRIS_RUNTIME_CACHE or
artifacts/a08-4-validation/downloads).
"""
from __future__ import annotations

import ast
import hashlib
import importlib
import json
import logging
import os
import tarfile
import time
from pathlib import Path

import pytest

from scripts import hermes_source as source

ROOT = Path(__file__).resolve().parents[1]
PATCH_ID = "preload-first-turn-at-start"
PATH = "gateway/run_startup.py"


def _pin():
    return json.loads((ROOT / "scripts/runtime_sources.json").read_text("utf-8"))["hermes"]


def test_the_patch_says_why_it_exists_and_when_to_drop_it():
    patch = next(item for item in _pin()["source_patches"] if item["id"] == PATCH_ID)
    assert [item["path"] for item in patch["files"]] == [PATH]
    assert "no request" in patch["reason"] and "Drop it when IRIS moves to Hermes 1.1" in patch["reason"]


@pytest.fixture(scope="module")
def engine():
    """(patched text of the file, every path of the pinned engine)."""
    pin = _pin()
    cache = Path(os.environ.get("IRIS_RUNTIME_CACHE") or ROOT / "artifacts/a08-4-validation/downloads")
    archive = cache / pin["source_archive_filename"]
    if not archive.is_file():
        pytest.skip(f"Hermes source archive not in the runtime cache: {archive}")
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == pin["source_archive_sha256"]
    prefix = pin["archive_prefix"] + "/"
    with tarfile.open(archive) as bundle:
        names = {name.removeprefix(prefix) for name in bundle.getnames()}
        upstream = bundle.extractfile(prefix + PATH).read()
    return source.apply_source_patch(PATH, upstream, source._validate_patches(pin)[PATH]).decode("utf-8"), names


@pytest.fixture
def preload(engine):
    """The function and its list, compiled alone out of the patched file."""
    wanted = [node for node in ast.parse(engine[0]).body
              if (isinstance(node, ast.FunctionDef) and node.name == "_preload_first_turn")
              or (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "_FIRST_TURN_MODULES")]
    assert len(wanted) == 2
    namespace = {"logger": logging.getLogger("preload-test"), "time": time}
    exec(compile(ast.Module(wanted, []), PATH, "exec"), namespace)
    return namespace


def test_every_module_it_loads_exists_in_the_pinned_engine(engine, preload):
    modules = preload["_FIRST_TURN_MODULES"]
    assert len(set(modules)) == len(modules) > 15
    missing = [name for name in modules if not name.startswith("openai.")
               and not {name.replace(".", "/") + ".py", name.replace(".", "/") + "/__init__.py"} & engine[1]]
    assert missing == []


def test_one_module_that_fails_does_not_stop_the_others(preload, monkeypatch):
    seen = []

    def load(name, package=None):
        seen.append(name)
        if len(seen) == 2:
            raise RuntimeError("broken module")

    monkeypatch.setattr(importlib, "import_module", load)
    preload["_preload_first_turn"](lambda: False)  # nor does an SDK that is not there
    assert tuple(seen) == preload["_FIRST_TURN_MODULES"]


def test_it_stops_between_modules_when_the_engine_is_closing(preload, monkeypatch):
    seen = []
    monkeypatch.setattr(importlib, "import_module", lambda name, package=None: seen.append(name))
    preload["_preload_first_turn"](lambda: len(seen) == 3)
    assert len(seen) == 3


def test_it_starts_after_the_warm_up_and_nothing_waits_for_it(engine):
    tree = ast.parse(engine[0])
    users = [node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef)
             and any(isinstance(child, ast.Attribute) and child.attr == "_first_turn_preload" for child in ast.walk(node))]
    assert len(users) == 1
    awaited = [ast.unparse(node.value) for node in ast.walk(users[0]) if isinstance(node, ast.Await)]
    assert awaited and not any("preload" in text for text in awaited)
    text = ast.unparse(users[0])
    assert text.index("Turn machinery warmed") < text.index("_first_turn_preload")
