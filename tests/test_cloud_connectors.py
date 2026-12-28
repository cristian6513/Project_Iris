"""Nous' hosted connectors go through Permisos (plugins study, phase 0; owner decision D1, 2026-12-09).

«Conectores en la nube» starts blocked. While it is blocked the profile carries
``tools.connectors.enabled: false`` (the switch every connector path in the engine reads) and the
``connections`` toolset in ``agent.disabled_toolsets``; «Permitir» undoes exactly what IRIS wrote.
The worker's own rules are in tests/test_api_tools_worker.py; these cover the wizard's first
write, the starts (gateway and Wake) and what Permisos shows.
"""

from __future__ import annotations

import asyncio
import json
import subprocess

import pytest
import yaml

import core.hermes_api_tools as policy
from core.capability_permissions import CAPABILITY_DEFINITIONS, CapabilityPermissionStore


@pytest.fixture
def hermes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.delenv("IRIS_RUNTIME_DESCRIPTOR", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    home = tmp_path / "hermes"
    home.mkdir()
    return home


def _write(home, config=None):
    from wizard.hermes_config import write_hermes_config

    if config is not None:
        (home / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8", newline="\n")
    write_hermes_config(llm_provider="openai", llm_api_key="clave-de-prueba", llm_model="gpt-prueba")
    return yaml.safe_load((home / "config.yaml").read_text("utf-8"))


def _ledger(home):
    path = home / "iris-permission-blocks.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


# ── The wizard's write: a new profile starts with hosted connectors off ──


def test_a_new_profile_starts_with_hosted_connectors_off_and_recorded(hermes_home):
    config = _write(hermes_home)
    assert config["tools"] == {"connectors": {"enabled": False}}
    assert config["nous"]["guest"] is False
    # Recorded as IRIS' own write, so «Permitir» puts the engine's default back.
    assert _ledger(hermes_home)["connectors"] == {"wrote": False, "before": None}


def test_the_wizard_keeps_the_workers_blocks_in_the_ledger(hermes_home):
    (hermes_home / "iris-permission-blocks.json").write_text(
        json.dumps({"schema": "iris.engine-blocks/v1", "owned": ["terminal"]}), "utf-8")
    _write(hermes_home)
    assert _ledger(hermes_home) == {"schema": "iris.engine-blocks/v1", "owned": ["terminal"],
                                    "connectors": {"wrote": False, "before": None}}


@pytest.mark.parametrize("tools", [
    {"connectors": {"enabled": True}},
    {"connectors": {"enabled": False}},
    {"connectors": True},
    "custom",
])
def test_the_wizard_never_rewrites_a_value_that_is_there(hermes_home, tools):
    config = _write(hermes_home, {"tools": tools})
    assert config["tools"] == tools  # the worker applies Permisos to explicit values
    assert "connectors" not in _ledger(hermes_home)


def test_the_wizard_keeps_other_tools_settings(hermes_home):
    config = _write(hermes_home, {"tools": {"other": {"x": 1}, "connectors": {"note": "keep"}}})
    assert config["tools"] == {"other": {"x": 1}, "connectors": {"note": "keep", "enabled": False}}


def test_with_cloud_connectors_allowed_the_wizard_writes_nothing(hermes_home):
    CapabilityPermissionStore().set_mode("connectors.cloud", "allow")
    config = _write(hermes_home)
    assert "tools" not in config
    assert "connectors" not in _ledger(hermes_home)


def test_an_unreadable_policy_counts_as_blocked(hermes_home, monkeypatch):
    from core import capability_permissions

    def broken(*_args, **_kwargs):
        raise OSError("unreadable")

    monkeypatch.setattr(capability_permissions, "engine_blocks", broken)
    assert _write(hermes_home)["tools"] == {"connectors": {"enabled": False}}


# ── The start step (before the gateway and Wake's hermes serve) ──


@pytest.fixture
def worker(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text("model: {default: m}\n", "utf-8")
    monkeypatch.setattr(policy, "get_hermes_config_path", lambda: home / "config.yaml")
    monkeypatch.setattr(policy, "get_hermes_repo", lambda: tmp_path)
    monkeypatch.setattr(policy, "hermes_python_prefix", lambda: ["hermes-python", "-E", "-s"])
    monkeypatch.setattr(policy, "hermes_subprocess_env", lambda: {"PATH": "fixture"})
    monkeypatch.setattr(policy, "hermes_timeout", lambda x: x)
    calls = []
    answer = {"line": "IRIS_API_TOOLS=" + json.dumps({"ok": True, "connectors": "off"})}

    def run(args, **kwargs):
        calls.append((args, kwargs["env"]["HERMES_HOME"]))
        return subprocess.CompletedProcess(args, 0, answer["line"], "")

    monkeypatch.setattr(policy.subprocess, "run", run)
    return home, calls, answer


def test_the_start_step_runs_only_the_connectors_part_with_permisos_blocks(worker, monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    home, calls, _ = worker
    assert policy.ensure_connectors_policy() == "off"
    (args, target), = calls
    assert target == str(home.resolve())
    assert "--connectors-only" in args
    blocks = args[args.index("--permission-blocks") + 1:args.index("--connectors-only")]
    assert blocks == ["connections"]  # the default policy: «Conectores en la nube» blocked


def test_with_connectors_allowed_the_start_step_asks_to_undo(worker, monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    _, calls, answer = worker
    CapabilityPermissionStore().set_mode("connectors.cloud", "allow")
    answer["line"] = "IRIS_API_TOOLS=" + json.dumps({"ok": True, "connectors": "restored"})
    assert policy.ensure_connectors_policy() == "restored"
    args = calls[0][0]
    assert args[args.index("--permission-blocks") + 1:args.index("--connectors-only")] == []


@pytest.mark.parametrize("line", ["", "IRIS_API_TOOLS=[]", "IRIS_API_TOOLS={\"connectors\": \"no es\"}",
                                  "IRIS_API_TOOLS=no-json"])
def test_an_unreadable_answer_is_reported_as_failed(worker, line):
    _, _, answer = worker
    answer["line"] = line
    assert policy.ensure_connectors_policy() == "failed"


def test_the_start_step_never_raises(worker, monkeypatch):
    def broken(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("hermes-python", 60)

    monkeypatch.setattr(policy.subprocess, "run", broken)
    assert policy.ensure_connectors_policy() == "failed"


def test_without_an_engine_there_is_nothing_to_run(monkeypatch):
    monkeypatch.setattr(policy, "hermes_python_prefix", lambda: None)
    assert policy.ensure_connectors_policy() == "unavailable"


def test_the_gateway_start_applies_the_connectors_policy_before_anything(hermes_home, monkeypatch):
    import wizard.app as wizard_app
    from wizard import hermes_config, health_check

    calls = []
    monkeypatch.setattr(hermes_config, "ensure_nous_guest_default", lambda: calls.append("guest") or "kept")
    monkeypatch.setattr(policy, "ensure_connectors_policy", lambda: calls.append("connectors") or "off")
    monkeypatch.setattr(hermes_config, "read_hermes_dotenv", lambda: {})

    async def up(*_args, **_kwargs):
        calls.append("probe")
        return {"ok": True}

    monkeypatch.setattr(health_check, "check_gateway_port", up)
    monkeypatch.setattr(health_check, "check_gateway_health", up)
    asyncio.run(wizard_app._start_gateway_impl())
    assert calls[:3] == ["guest", "connectors", "probe"]


def test_wake_applies_the_connectors_policy_before_hermes_serve(hermes_home, monkeypatch, tmp_path):
    from unittest.mock import AsyncMock, patch

    from core.hermes_wake import HermesGatewayError, HermesWakeRuntime
    from wizard import hermes_config

    order = []
    monkeypatch.setattr(hermes_config, "ensure_nous_guest_default", lambda: order.append("guest") or "kept")
    monkeypatch.setattr(policy, "ensure_connectors_policy", lambda: order.append("connectors") or "failed")

    async def spawn(*_args, **_kwargs):
        order.append("serve")
        raise PermissionError("blocked")

    with (
        patch("core.hermes_wake.hermes_command_prefix", return_value=["hermes"]),
        patch("core.hermes_wake.get_hermes_repo", return_value=tmp_path),
        patch("core.hermes_wake.asyncio.create_subprocess_exec", new=AsyncMock(side_effect=spawn)),
    ):
        with pytest.raises(HermesGatewayError):
            asyncio.run(HermesWakeRuntime().ensure_gateway())
    assert order == ["guest", "connectors", "serve"]  # a failed step never stops Wake


# ── What Permisos shows ──


def _definition():
    return next(row for row in CAPABILITY_DEFINITIONS if row["id"] == "connectors.cloud")


def test_the_capability_says_where_the_data_goes_without_naming_the_engine():
    definition = _definition()
    assert definition["label"] == "Conectores en la nube"
    assert definition["category"] == "network"
    assert definition["engine_toolsets"] == ["connections"]
    for key in ("description", "note", "allow_notice"):
        text = definition[key]
        assert "Nous" in text and "hermes" not in text.lower(), key
    assert "pasan por" in definition["allow_notice"]


def test_the_capability_says_it_can_also_write_without_asking():
    """«Permitir» opens every tool of every linked app, writes included, and the engine asks nothing
    before a connector call: the person reads that before choosing (no confirmation exists yet)."""
    definition = _definition()
    for key in ("description", "note", "allow_notice"):
        text = definition[key]
        assert all(word in text for word in ("leer", "enviar", "cambiar", "borrar")), key
    for key in ("note", "allow_notice"):
        assert "sin preguntarte" in definition[key], key
    assert "engañarlo" in definition["allow_notice"]  # what it reads may carry instructions
    # Gmail linked at Nous is reachable here whatever «Correo y Calendario en el chat» says.
    assert "Gmail" in definition["note"] and "Correo y Calendario en el chat" in definition["note"]


def test_permisos_receives_the_allow_notice(tmp_path):
    rows = CapabilityPermissionStore(tmp_path / "permissions.json").snapshot()["capabilities"]
    row = next(item for item in rows if item["id"] == "connectors.cloud")
    assert row["mode"] == "deny" and row["modes"] == ["deny", "allow"]
    assert row["allow_notice"] == _definition()["allow_notice"]
