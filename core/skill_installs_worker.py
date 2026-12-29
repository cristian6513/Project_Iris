"""Executed as a file by the engine's Python; deliberately imports no Iris modules.

Installs one AI skill, or adds one MCP server, for ``core.skill_installs``, and stops halfway to
ask. It runs the engine's own installer: the same download, quarantine, security scan and rules. The
engine asks its question in ``_confirm_install``, once the scan allows the skill: here that question
prints ``IRIS_INSTALL_REVIEW=<json>`` and waits for one line on stdin, which Core writes after the
person answered in a Windows box. So what is installed is exactly what was scanned and shown: it
is never downloaded twice. Never uses ``--force``.

Input, one JSON line on stdin: ``{"op": "skill", "id": …}`` or ``{"op": "mcp", "name": …, "config":
{…}}``; then ``yes`` or anything else. Output: ``IRIS_INSTALL_REVIEW=`` (at most once) and one
``IRIS_INSTALL_RESULT=``. The review carries counts per kind of finding, never text of the skill:
a stranger wrote it. No value of an environment variable is printed.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import io
import json
import os
import sys
from collections import Counter
from pathlib import Path

REVIEW = "IRIS_INSTALL_REVIEW="
RESULT = "IRIS_INSTALL_RESULT="


class Refused(Exception):
    """``code`` is one of core.skill_installs' message keys."""


def _say(prefix: str, payload: dict) -> None:
    sys.__stdout__.write(prefix + json.dumps(payload, sort_keys=True) + "\n")
    sys.__stdout__.flush()


def ask(review: dict) -> bool:
    _say(REVIEW, review)
    return sys.stdin.readline().strip() == "yes"


def _sibling(name: str):
    """The engine's private Python does not look for modules next to this file."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_skill(identifier: str) -> dict:
    from hermes_cli import skills_hub as hub
    from rich.console import Console
    from tools.skill_policy import refusal
    from tools.skills_hub_models import source_url_for_bundle

    if refusal(identifier):  # skills.sh, ClawHub or a revoked repository: say so, not «failed»
        raise Refused("refused_source")
    seen: dict = {"attempt": {}, "asked": False}
    scan, install = hub._scan_quarantined, hub._install_skill

    def scanned(*args, **kwargs):
        seen["scan"] = scan(*args, **kwargs)
        return seen["scan"]

    def installing(*args, attempt=None, **kwargs):
        seen["attempt"] = attempt if attempt is not None else {}
        return install(*args, attempt=seen["attempt"], **kwargs)

    def confirm(_console, bundle, _category, official) -> bool:
        findings = Counter(finding.category for finding in seen["scan"].findings)
        upstream = hub._upstream_repo(bundle) if official else None
        seen.update(asked=True, name=bundle.name)
        return ask({"kind": "skill", "name": bundle.name, "official": bool(official and not upstream),
                    "trust": seen["scan"].trust_level, "files": len(bundle.files), "findings": dict(findings),
                    "origin": f"https://github.com/{upstream}" if upstream else source_url_for_bundle(bundle)})

    hub._scan_quarantined, hub._install_skill, hub._confirm_install = scanned, installing, confirm
    # The engine's other two questions (a page's skill without a name or a folder) read the keyboard.
    hub._prompt_for_category = lambda *_args, **_kwargs: ""
    hub._prompt_for_skill_name = lambda *_args, **_kwargs: None
    installed = hub.do_install(identifier, console=Console(file=io.StringIO()))
    if installed:
        return {"name": seen.get("name") or identifier.rsplit("/", 1)[-1]}
    if installed is None:
        raise Refused("declined" if seen["asked"] else "already_installed")
    raise Refused(seen["attempt"].get("failure_class") or "unknown")


def add_mcp(name: str, config: dict) -> dict:
    from hermes_cli import managed_scope
    from hermes_cli.config import atomic_config_write, is_managed, require_readable_config_before_write
    from hermes_cli.mcp_security import validate_mcp_server_entry

    home = Path(os.environ["HERMES_HOME"]).resolve()
    path = home / "config.yaml"

    def read() -> dict:
        raw = require_readable_config_before_write(path) if path.exists() else {}
        servers = raw.get("mcp_servers")
        if is_managed() or managed_scope.is_key_managed("mcp_servers") \
                or (servers is not None and not isinstance(servers, dict)):
            raise Refused("managed")
        if name in (servers or {}):
            raise Refused("already_installed")
        return raw

    read()
    if validate_mcp_server_entry(name, config):
        raise Refused("scan_blocked")
    if not ask({"kind": "mcp", "name": name}):
        raise Refused("declined")
    with _sibling("engine_plugins_worker")._iris_config_lock(home):
        replacement = copy.deepcopy(read())  # again: the person may have taken two minutes
        replacement["mcp_servers"] = {**(replacement.get("mcp_servers") or {}), name: {**config, "enabled": True}}
        atomic_config_write(path, replacement)
    return {"name": name}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hermes-root", required=True)
    root = str(Path(parser.parse_args().hermes_root).resolve())
    sys.path.insert(0, root)
    request = json.loads(sys.stdin.readline())
    sys.stdout = io.StringIO()  # the engine's own messages: only _say speaks to Core
    try:
        done = install_skill(request["id"]) if request["op"] == "skill" else add_mcp(request["name"], request["config"])
        payload = {"ok": True, **done}
    except Refused as exc:
        payload = {"ok": False, "code": str(exc)}
    except Exception as exc:  # its text can quote the profile or the skill: only its class leaves
        payload = {"ok": False, "code": "unknown", "why": type(exc).__name__}
    _say(RESULT, payload)
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
