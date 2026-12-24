"""Fetch what the engine tests need: the pinned AI engine, its Python and its packages.

    uv run --no-sync python -m scripts.prepare_test_engine --output <new folder>
        --cache-root <downloads> --uv <uv.exe> [--offline]

For .github/workflows/windows-nightly.yml. Every file comes from scripts/runtime_sources.json and
scripts/locks and must match its SHA-256, as in a release (scripts/prepare_private_runtime.py),
but nothing here is shipped: it carries no notices, and leaves out the packages a release builds
or excludes itself (PyAV, fetch-use). It is never run on a user's PC.

Prints the environment the tests read (tests/test_engine_contract.py and the tests of the engine's
own files) as NAME=value lines, ready for $GITHUB_ENV.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts import prepare_private_runtime as runtime
from scripts.hermes_source import extract_hermes_source

ROOT = Path(__file__).resolve().parents[1]


def prepare(output: Path, cache: Path, uv: Path, pin: dict, *, offline: bool = False) -> dict[str, str]:
    cache = Path(cache).absolute()
    cache.mkdir(parents=True, exist_ok=True)
    engine, python = pin["hermes"], runtime.runtime_python(pin, "hermes")

    def source(item: dict) -> Path:
        return runtime.cached_archive(cache, {
            "filename": item["source_archive_filename"], "sha256": item["source_archive_sha256"],
            "url": item["source_url"]}, offline=offline)

    archive = source(engine)
    plugins = {plugin["id"]: source(plugin) for plugin in engine.get("bundled_plugins", [])}
    interpreter_archive = runtime.cached_archive(cache, python, offline=offline)
    tag = runtime.python_tag(python)
    lock = runtime.regular_file(ROOT / f"scripts/locks/hermes-windows-cp{tag}.txt",
                                pin["locks"]["hermes"]["sha256"])
    packages = runtime.effective_lock(
        lock.read_text("utf-8"), [item for item in runtime.local_wheels(pin) if item["lock"] == "hermes"],
        runtime.target_environment(python),
        [item for item in runtime.local_exclusions(pin) if item["lock"] == "hermes"])

    # The same layout as an installed IRIS: the interpreter's path file points at ../../hermes.
    stage = runtime.new_directory(output)
    extract_hermes_source(archive, stage / "hermes", engine, plugins)
    home = stage / "runtimes" / "hermes"
    runtime.extract_python(interpreter_archive, home, python)
    runtime.interpreter_paths(home, hermes=True, tag=tag)
    (stage / "packages.txt").write_text(packages, encoding="utf-8", newline="\n")
    runtime.install_locked(uv, home / "python.exe", stage / "packages.txt", cache, offline=offline)
    return {"IRIS_ENGINE_ROOT": str(stage / "hermes"), "IRIS_ENGINE_PYTHON": str(home / "python.exe"),
            "IRIS_RUNTIME_CACHE": str(cache)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache-root", type=Path, required=True)
    parser.add_argument("--uv", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    pin = json.loads((ROOT / "scripts/runtime_sources.json").read_text("utf-8"))
    for name, value in prepare(args.output, args.cache_root, args.uv, pin, offline=args.offline).items():
        print(f"{name}={value}")


if __name__ == "__main__":
    main()
