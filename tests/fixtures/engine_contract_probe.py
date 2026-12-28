"""Run by the AI engine's own Python (tests/test_engine_contract.py): imports what IRIS uses.

Reads the requirements as JSON from stdin and prints, as its last line, which ones the engine
does not meet. No network, no IRIS modules; the caller gives it a throwaway home.
"""
from __future__ import annotations

import importlib
import json
import socket
import sys
from pathlib import Path
from types import ModuleType


def _no_network(*_args, **_kwargs):
    raise OSError("network disabled in the engine contract test")


def _problem(root: Path, requirement: dict) -> str:
    """Why the engine does not meet one requirement ('' when it does)."""
    module = requirement["module"]
    try:
        found = importlib.import_module(module)
    except BaseException as exc:  # an engine module may end the process on import
        return f"import {module}: {type(exc).__name__}: {exc}"
    origin = getattr(found, "__file__", None) or next(iter(getattr(found, "__path__", [])), "")
    if not origin or not Path(origin).resolve().is_relative_to(root):
        return f"import {module}: not the engine's own module ({origin or 'no file'})"
    name = requirement["name"]
    value = found
    if name:
        if not hasattr(found, name):
            try:
                importlib.import_module(f"{module}.{name}")
            except ImportError:
                return f"from {module} import {name}: it no longer exists"
        value = getattr(found, name)
    # «kb.create_task» on an imported module: the attributes IRIS reads from it.
    missing = []
    for chain in requirement["attributes"]:
        current, walked = value, name or module
        for part in chain.split("."):
            if not isinstance(current, ModuleType):
                break
            walked = f"{walked}.{part}"
            if not hasattr(current, part):
                missing.append(f"{walked}: it no longer exists")
                break
            current = getattr(current, part)
    return "; ".join(missing)


def main() -> int:
    answer = sys.stdout  # tui_gateway points sys.stdout at stderr when it is imported
    request = json.loads(sys.stdin.read())
    root = Path(request["root"]).resolve(strict=True)
    socket.socket.connect = _no_network
    socket.socket.connect_ex = _no_network
    socket.getaddrinfo = _no_network
    sys.path.insert(0, str(root))
    sys.argv = ["engine-contract"]
    failures = []
    for check in request["checks"]:
        # Any one alternative is enough: IRIS falls back to the others.
        problems = []
        for alternative in check["alternatives"]:
            missing = list(filter(None, (_problem(root, item) for item in alternative)))
            if not missing:
                problems = []
                break
            problems.extend(missing)
        if problems:
            failures.append(f"{check['where']}: " + "; ".join(problems))
    # A top-level name of the engine the test does not know about would go unchecked.
    unknown = [name for name in request["unclassified"]
               if (root / name).is_dir() or (root / f"{name}.py").is_file()]
    modules = sum(name.partition(".")[0] in request["packages"] for name in sys.modules)
    result = {"failures": failures, "unclassified": unknown, "modules": modules}
    print("\n" + json.dumps(result), file=answer, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
