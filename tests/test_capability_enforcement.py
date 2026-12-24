"""Every permission in Permisos does something (owner's rule, 2026-12-08).

A declared capability must be either evaluated by IRIS (its id is read somewhere in Core or
the wizard, outside the store), or applied in the AI engine (``engine_toolsets``, through
``engine_blocks``), or listed below as informative. A new capability that nobody evaluates
fails here instead of becoming a switch that changes nothing.
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import capability_permissions as permissions
from core.capability_permissions import (
    CAPABILITY_DEFINITIONS,
    INFORMATIVE_CAPABILITIES,
    PRESETS,
    CapabilityPermissionStore,
    capability_enforcement,
    capability_modes,
    engine_blocks,
)

ROOT = Path(__file__).resolve().parents[1]

# Shown in Permisos without a choice ("Lo decide el motor de IA"). Keep it short and explicit:
# adding an id here is a decision, with its reason in the capability's note.
INFORMATIVE: frozenset[str] = frozenset()

IDS = [definition["id"] for definition in CAPABILITY_DEFINITIONS]


def _ids_read_by_iris() -> set[str]:
    """Capability ids written as string literals in Core and the wizard, outside the store itself."""
    found: set[str] = set()
    wanted = set(IDS)
    for folder in ("core", "wizard"):
        for path in (ROOT / folder).rglob("*.py"):
            if path.name == "capability_permissions.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
            found.update(node.value for node in ast.walk(tree)
                         if isinstance(node, ast.Constant) and node.value in wanted)
    return found


def test_the_informative_list_is_the_stores_own():
    assert INFORMATIVE == INFORMATIVE_CAPABILITIES


def test_every_declared_capability_is_evaluated_or_explicitly_informative():
    read = _ids_read_by_iris()
    unused = [capability for capability in IDS
              if capability not in read and capability_enforcement(capability) not in {"engine", "both"}
              and capability not in INFORMATIVE]
    assert unused == [], (
        f"Nadie evalúa {unused}: haz que IRIS lo lea, dale engine_toolsets o ponlo en INFORMATIVE con su motivo.")


def test_informative_capabilities_offer_no_choice():
    for capability in IDS:
        if capability in INFORMATIVE:
            assert capability_modes(capability) == () and capability_enforcement(capability) == "info"
        else:
            assert capability_modes(capability), capability


@pytest.mark.parametrize("capability", IDS)
def test_defaults_and_presets_use_only_the_modes_offered(capability):
    definition = next(row for row in CAPABILITY_DEFINITIONS if row["id"] == capability)
    offered = capability_modes(capability)
    if capability not in INFORMATIVE:
        assert definition["default_mode"] in offered
    for preset in PRESETS.values():
        if capability in preset:
            assert preset[capability] in offered or capability in INFORMATIVE


# Engine capabilities that start blocked, and why. Adding one is a decision: what worked before
# an update must keep working, so only something new to IRIS may start blocked.
BLOCKED_BY_DEFAULT = {
    # Nous' hosted connectors (Gmail, Drive, Slack...): owner decision D1, 2026-12-09.
    "connectors.cloud": (permissions.CLOUD_CONNECTORS_TOOLSET,),
}


@pytest.mark.parametrize("capability", [row["id"] for row in CAPABILITY_DEFINITIONS if row.get("engine_toolsets")])
def test_an_engine_capability_turns_its_toolsets_off_when_blocked(tmp_path, capability):
    store = CapabilityPermissionStore(tmp_path / "permissions.json")
    toolsets = set(next(row for row in CAPABILITY_DEFINITIONS if row["id"] == capability)["engine_toolsets"])
    if capability in BLOCKED_BY_DEFAULT:
        assert toolsets <= set(engine_blocks(store))  # blocked until the person allows it
    else:
        assert not toolsets & set(engine_blocks(store))  # nothing else blocked by default
    store.set_mode(capability, "deny")
    assert toolsets <= set(engine_blocks(store))
    store.set_mode(capability, "allow")
    assert not toolsets & set(engine_blocks(store))


def test_the_default_policy_blocks_only_what_is_new_in_the_engine(tmp_path):
    """What worked before stays working: the defaults keep every engine toolset on, except the
    ones listed in ``BLOCKED_BY_DEFAULT`` (hosted connectors were never offered by IRIS)."""
    expected = tuple(sorted(name for names in BLOCKED_BY_DEFAULT.values() for name in names))
    assert engine_blocks(CapabilityPermissionStore(tmp_path / "permissions.json")) == expected
    for capability in BLOCKED_BY_DEFAULT:
        definition = next(row for row in CAPABILITY_DEFINITIONS if row["id"] == capability)
        assert definition["default_mode"] == "deny" and capability_modes(capability) == ("deny", "allow")


def test_allowing_cloud_connectors_leaves_the_engine_with_no_block(tmp_path):
    store = CapabilityPermissionStore(tmp_path / "permissions.json")
    store.set_mode("connectors.cloud", "allow")
    assert engine_blocks(store) == ()
    assert capability_enforcement("connectors.cloud") == "engine"
    for preset in PRESETS.values():
        assert preset["connectors.cloud"] == "deny"  # no preset turns them on


def test_background_tasks_on_ask_turn_off_the_engines_own_delegation(tmp_path):
    """«Preguntar» is IRIS' dialog; the engine cannot ask, so its delegate tool is off meanwhile."""
    store = CapabilityPermissionStore(tmp_path / "permissions.json")
    store.set_mode("agents.delegate", "ask")
    assert engine_blocks(store) == (permissions.CLOUD_CONNECTORS_TOOLSET, "delegation")
    assert capability_enforcement("agents.delegate") == "both"


def test_blocking_mcp_names_every_server_and_the_console_names_code_execution(tmp_path):
    store = CapabilityPermissionStore(tmp_path / "permissions.json")
    store.set_mode("mcp.execute", "deny")
    store.set_mode("terminal.execute", "deny")
    assert engine_blocks(store) == (
        "code_execution", permissions.CLOUD_CONNECTORS_TOOLSET, permissions.MCP_ALL_SERVERS, "terminal")


def test_a_section_skips_capabilities_without_that_mode(tmp_path):
    store = CapabilityPermissionStore(tmp_path / "permissions.json")
    category = next(row["category"] for row in CAPABILITY_DEFINITIONS if row["id"] == "terminal.execute")
    store.set_section(category, "ask")
    modes = {row["id"]: row["mode"] for row in store.snapshot()["capabilities"]}
    assert modes["terminal.execute"] == "allow"  # it has no «Preguntar»: left as it was


def test_permission_texts_never_name_the_engine():
    for definition in CAPABILITY_DEFINITIONS:
        for key in ("label", "description", "note", "category_label"):
            assert "hermes" not in str(definition.get(key, "")).lower(), (definition["id"], key)


def test_permisos_says_that_the_terminal_can_still_change_files():
    """Blocking the files does not block the terminal: the owner wants it said, not another lock."""
    notes = {row["id"]: row["note"] for row in CAPABILITY_DEFINITIONS if row.get("note")}
    terminal = next(row["label"] for row in CAPABILITY_DEFINITIONS if row["id"] == "terminal.execute")
    for capability in ("files.read", "files.write"):
        assert f"Si «{terminal}» sigue en Permitir, Iris todavía puede" in notes[capability], capability
        assert "con órdenes de la consola" in notes[capability], capability
    assert "bloquea también ese permiso" in notes["files.write"]
    assert "cambiar archivos, aunque bloquees los permisos de archivos" in notes["terminal.execute"]


def test_a_vision_return_is_not_presented_while_notices_are_blocked(monkeypatch):
    from core import websocket_server as server

    calls = []
    monkeypatch.setattr(server, "_vision_backend_busy", lambda: False)
    monkeypatch.setattr(server, "_proactive_notices_blocked", lambda: True)
    monkeypatch.setattr(server, "_vision_assistant",
                        SimpleNamespace(return_presentation=lambda *args, **kwargs: calls.append("presented")))
    monkeypatch.setattr(server.IRISConfig, "load", classmethod(lambda cls: calls.append("config")))
    asyncio.run(server._present_vision_notification({"kind": "returned", "id": "n1"}))
    assert calls == []


def test_unreadable_permissions_count_as_blocked_notices(monkeypatch):
    from core import websocket_server as server

    def broken(*args, **kwargs):
        raise OSError("unreadable")

    monkeypatch.setattr(server._capability_store, "evaluate", broken)
    assert server._proactive_notices_blocked() is True


def test_every_notice_iris_shows_on_her_own_checks_permisos():
    """Every way a notice appears or is read unasked checks «Avisos que Iris muestra por su cuenta»."""
    source = (ROOT / "core" / "websocket_server.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for name in ("_tick_calendar", "_present_app_notice", "_offer_inbox_notice", "_deliver_background_task",
                 "_present_vision_notification", "_voice_eligible", "_cron_hold_reason"):
        names = {node.id for node in ast.walk(functions[name]) if isinstance(node, ast.Name)}
        assert "_proactive_notices_blocked" in names, name
    reminders = {node.id for node in ast.walk(functions["_deliver_cron_output"]) if isinstance(node, ast.Name)}
    assert "_cron_hold_reason" in reminders  # a scheduled task's result, through its reasons to wait
