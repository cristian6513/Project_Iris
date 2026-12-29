"""The pinned engine installs a skill or an MCP server for IRIS, and only after a yes.

tests/test_engine_contract.py says where the engine comes from. tests/fixtures/engine_skill_installs_probe.py
runs IRIS' own worker inside it, in a throwaway home and without network.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from test_engine_contract import pinned_engine

from core.hermes_api_tools_worker import INSTALL_COMMANDS_OFF
from core.skill_installs import FINDINGS, MESSAGES
from scripts.verify_hermes_contract import isolated_environment

CORE = Path(__file__).resolve().parents[1] / "core"
PROBE = Path(__file__).resolve().parent / "fixtures" / "engine_skill_installs_probe.py"


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    root, python = pinned_engine()
    home = tmp_path_factory.mktemp("skill-installs")
    result = subprocess.run([str(python), "-E", "-s", "-B", "-X", "utf8", str(PROBE), str(root), str(home), str(CORE)],
                            cwd=home, env=isolated_environment(home), capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stderr[-4000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_a_no_leaves_nothing_and_a_yes_installs_what_was_scanned(engine):
    no, yes, again = engine["no"], engine["yes"], engine["again"]
    assert no["outcome"] == {"ok": False, "code": "declined"} and no["folders"] == []
    assert yes["outcome"] == {"ok": True, "name": "plain"} and yes["folders"] == ["plain"]
    assert yes["asked"][0]["origin"] == "https://github.com/invented-owner/good-kit/tree/treesha/skills/plain"
    assert yes["asked"][0]["findings"] == {} and yes["asked"][0]["trust"] == "community"
    assert again["outcome"] == {"ok": False, "code": "already_installed"} and again["asked"] == []


def test_the_scanner_stops_a_dangerous_skill_before_the_question(engine):
    assert engine["dangerous"]["outcome"] == {"ok": False, "code": "scan_blocked"}
    assert engine["dangerous"]["asked"] == [] and engine["dangerous"]["folders"] == ["plain"]


def test_an_official_skill_with_findings_shows_them(engine):
    [review] = engine["official"]["asked"]
    assert review["official"] is True and review["findings"] and set(review["findings"]) <= set(FINDINGS)


@pytest.mark.parametrize("case", ["skills_sh", "clawhub"])
def test_the_refused_sites_stay_refused(engine, case):
    assert engine[case]["outcome"] == {"ok": False, "code": "refused_source"} and engine[case]["asked"] == []
    assert engine["asked_addresses_of_refused"] == []


def test_every_reason_of_the_engine_has_a_message(engine):
    assert set(engine["failure_classes"]) <= set(MESSAGES), "a new reason of the engine needs its words"


def test_a_server_reaches_the_profile_only_after_a_yes(engine):
    assert engine["mcp_no"]["outcome"]["code"] == "declined" and engine["mcp_no"]["servers"] == {}
    assert engine["mcp_yes"]["outcome"] == {"ok": True, "name": "mini"}
    assert engine["mcp_yes"]["servers"] == {"mini": {"command": "npx", "args": ["-y", "x"], "env": {"A": "${A}"}, "enabled": True}}
    assert engine["mcp_again"]["outcome"]["code"] == "already_installed"
    assert engine["mcp_bad"]["outcome"]["code"] == "scan_blocked" and engine["mcp_bad"]["asked"] == []
    assert engine["model_kept"] == "x", "the rest of the profile stays"


def test_the_ai_cannot_run_the_engines_own_install_commands(engine):
    assert engine["rules"] == ["*mi regla*", *INSTALL_COMMANDS_OFF], "the person's own rules stay first"
    assert engine["mode"] == "smart"
    assert {command for command, rule in engine["blocked"].items() if rule is None} == set()
    assert {command for command, rule in engine["free"].items() if rule is not None} == set()
