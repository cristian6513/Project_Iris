from __future__ import annotations

import copy
import sys
from types import ModuleType

import pytest
import yaml

from core.hermes_api_tools_worker import repair


@pytest.fixture
def hermes(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("HERMES_MANAGED_DIR", raising=False)
    mapping = {
        "file": {"write_file", "read_file"},
        "terminal": {"terminal"},
        "web": {"search"},
        "delegation": {"delegate_task"},
        "code_execution": {"execute_code"},
    }

    def resolve(name):
        return (
            set().union(*mapping.values())
            if name in {"all", "*", "hermes-api-server"}
            else mapping.get(name, set())
        )

    def load(path, **kwargs):
        data = yaml.safe_load(path.read_text("utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError("invalid config")
        return data

    def string_list(value):
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return [str(item).strip() for item in value or () if str(item).strip()]

    def selected(cfg, platform, **kwargs):
        # As Hermes: ``agent.disabled_toolsets`` is subtracted last, by name.
        names = set((cfg.get("platform_toolsets") or {}).get(platform, ["hermes-api-server"]))
        agent = cfg.get("agent") if isinstance(cfg.get("agent"), dict) else {}
        return names - set(string_list(agent.get("disabled_toolsets")))

    def expand(names, platform):
        return {key for key, value in mapping.items() if value <= names}

    def replace(path, data):
        path.write_text(yaml.safe_dump(data, allow_unicode=True), "utf-8")

    def omitted(existing, proposed, prefix=()):
        """Hermes' ``_omitted_config_paths`` (0.23.3 and 1.0.0)."""
        paths = []
        for key, old in existing.items():
            path = (*prefix, str(key))
            if key not in proposed:
                paths.append(".".join(path))
            elif isinstance(old, dict):
                new = proposed[key]
                paths += omitted(old, new, path) if isinstance(new, dict) else [".".join(path)] if old else []
        return paths

    def write(path, data):
        # As Hermes' atomic_config_write: a write that would drop a key is refused (checked on
        # the real 0.23.3 and 1.0.0 writers, 2026-12-09); atomic_config_replace deletes on purpose.
        existing = (yaml.safe_load(path.read_text("utf-8")) or {}) if path.exists() else {}
        if omitted(existing, data):
            raise RuntimeError("would lose settings omitted by this write")
        replace(path, data)

    objects = {
        "hermes_cli": {},
        "hermes_cli.managed_scope": {
            "_DEFAULT_MANAGED_DIR": tmp_path / "managed",
            "is_key_managed": lambda key: False,
        },
        "hermes_cli.config": {
            "atomic_config_write": write,
            "atomic_config_replace": replace,
            "is_managed": lambda: False,
            "require_readable_config_before_write": load,
        },
        "hermes_cli.config_effective": {"load_user_config_effective": load},
        "hermes_cli.plugins": {"discover_plugins": lambda: None},
        "hermes_cli.tools_config": {
            "_configurable_subset_of": expand,
            "_get_platform_tools": selected,
        },
        "toolsets": {"resolve_toolset": resolve},
        "agent": {},
        "agent.skill_utils": {"parse_config_string_list": string_list},
    }
    mods = {}
    for name, attrs in objects.items():
        m = ModuleType(name)
        m.__dict__.update(attrs)
        mods[name] = m
        monkeypatch.setitem(sys.modules, name, m)
    mods["hermes_cli"].managed_scope = mods["hermes_cli.managed_scope"]
    mods["hermes_cli"].config = mods["hermes_cli.config"]
    mods["hermes_cli"].plugins = mods["hermes_cli.plugins"]
    original = {
        "model": {"default": "modelo ñ", "provider": "fixture"},
        "agent": {"disabled_toolsets": ["memory"]},
        "platform_toolsets": {"api_server": ["all"], "telegram": ["delegation"]},
        "other": {"nested": ["keep"]},
    }
    (home / "config.yaml").write_text(yaml.safe_dump(original, allow_unicode=True), "utf-8")
    return home, mods, original


@pytest.mark.parametrize(
    "tools",
    [
        ["all"],
        ["*"],
        ["file", "all"],
        ["hermes-api-server"],
        ["file", "delegation", "code_execution"],
    ],
)
def test_normalization_preserves_every_other_setting(hermes, tools):
    home, _, original = hermes
    original["platform_toolsets"]["api_server"] = tools
    (home / "config.yaml").write_text(yaml.safe_dump(original, allow_unicode=True), "utf-8")
    result = repair(["delegation", "code_execution"])
    assert result["ok"]
    after = yaml.safe_load((home / "config.yaml").read_text("utf-8"))
    safe = after["platform_toolsets"].pop("api_server")
    expected = copy.deepcopy(original)
    expected["platform_toolsets"].pop("api_server")
    expected["nous"] = {"guest": False}  # keep_nous_guest_off: the profile never chose
    assert after == expected
    assert "file" in safe
    assert not set(safe) & {"all", "*", "hermes-api-server", "delegation", "code_execution"}


def test_managed_restriction_is_not_overwritten(hermes):
    home, mods, _ = hermes
    mods["hermes_cli.managed_scope"].is_key_managed = lambda key: True
    before = (home / "config.yaml").read_bytes()
    assert not repair(["delegation", "code_execution"])["ok"]
    assert (home / "config.yaml").read_bytes() == before


def test_model_edit_during_resolution_is_kept(hermes):
    home, mods, _ = hermes
    original = mods["hermes_cli.tools_config"]._configurable_subset_of
    changed = []

    def expand(names, platform):
        if not changed:
            changed.append(True)
            cfg = yaml.safe_load((home / "config.yaml").read_text("utf-8"))
            cfg["model"]["default"] = "new-model"
            (home / "config.yaml").write_text(yaml.safe_dump(cfg), "utf-8")
        return original(names, platform)

    mods["hermes_cli.tools_config"]._configurable_subset_of = expand
    assert repair(["delegation", "code_execution"])["ok"]
    assert (
        yaml.safe_load((home / "config.yaml").read_text("utf-8"))["model"]["default"] == "new-model"
    )


def test_post_write_verification_rejects_an_ineffective_writer(hermes):
    _, mods, _ = hermes
    mods["hermes_cli.config"].atomic_config_write = lambda path, data: None
    assert not repair(["delegation", "code_execution"])["ok"]


# Hermes 0.23 dropped the launch gate of Nous' free tier (2026-11-20): Iris keeps it off
# for profiles that never chose, without ever blocking a turn on it.


def _config(home):
    return yaml.safe_load((home / "config.yaml").read_text("utf-8"))


def _write_config(home, data):
    (home / "config.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), "utf-8")


def test_an_unset_guest_is_written_off_and_other_nous_keys_are_kept(hermes):
    home, _, original = hermes
    _write_config(home, {**original, "nous": {"portal": "keep"}})
    assert repair(["delegation", "code_execution"])["ok"]
    assert _config(home)["nous"] == {"portal": "keep", "guest": False}


@pytest.mark.parametrize("value", [True, False, None])
def test_an_explicit_guest_choice_is_kept(hermes, value):
    home, _, original = hermes
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]}, "nous": {"guest": value}})
    before = (home / "config.yaml").read_bytes()
    assert repair(["delegation", "code_execution"])["ok"]
    assert (home / "config.yaml").read_bytes() == before


def test_a_managed_guest_key_is_not_written(hermes):
    home, mods, original = hermes
    mods["hermes_cli.managed_scope"].is_key_managed = lambda key: key == "nous.guest"
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]}})
    assert repair(["delegation", "code_execution"])["ok"]
    assert "nous" not in _config(home)


def test_an_unexpected_nous_value_is_left_alone(hermes):
    home, _, original = hermes
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]}, "nous": "custom"})
    assert repair(["delegation", "code_execution"])["ok"]
    assert _config(home)["nous"] == "custom"


def test_no_profile_config_gets_no_guest_file(hermes):
    from core.hermes_api_tools_worker import keep_nous_guest_off

    home, _, _ = hermes
    (home / "config.yaml").unlink()
    keep_nous_guest_off(home / "config.yaml", [home / "config.yaml", home / ".env"])
    assert not (home / "config.yaml").exists()


def test_a_failing_guest_step_never_blocks_the_tool_policy(hermes):
    home, mods, _ = hermes

    def broken(key):
        if key == "nous.guest":
            raise RuntimeError("unexpected Hermes API")
        return False

    mods["hermes_cli.managed_scope"].is_key_managed = broken
    result = repair(["delegation", "code_execution"])
    assert result["ok"]
    assert "nous" not in _config(home)
    assert not set(_config(home)["platform_toolsets"]["api_server"]) & {"all", "delegation"}


# Hermes 1.0.0 dropped the subagent cap of 250 steps (config migration 57, 2026-12-09): Iris
# writes it back while the profile has no value of its own, never blocking a turn on it.


def _engine_default(mods, value, skills=None):
    # skills: Hermes 0.23.3 has no skills.index_desc_limit (fixed width of 60); 1.0.0 has 60.
    mods["hermes_cli.config"].DEFAULT_CONFIG = {"delegation": {"max_iterations": value},
                                                "skills": skills or {}}


def test_hermes_1_0_profile_without_a_cap_gets_250_and_other_delegation_keys_stay(hermes):
    home, mods, original = hermes
    _engine_default(mods, None)
    _write_config(home, {**original, "delegation": {"model": "keep"}})
    assert repair(["delegation", "code_execution"])["ok"]
    assert _config(home)["delegation"] == {"model": "keep", "max_iterations": 250}


def test_the_cap_is_written_before_the_gateway_starts_too(hermes):
    from core.hermes_api_tools_worker import connectors_only

    home, mods, original = hermes
    _engine_default(mods, None)
    assert connectors_only(["connections"])["ok"]
    assert _config(home)["delegation"] == {"max_iterations": 250}
    assert _config(home)["model"] == original["model"]


@pytest.mark.parametrize("value", [40, 250, 0, -1, "unlimited", None])
def test_a_cap_the_person_chose_is_kept(hermes, value):
    home, mods, original = hermes
    _engine_default(mods, None)
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]},
                         "nous": {"guest": False}, "delegation": {"max_iterations": value}})
    before = (home / "config.yaml").read_bytes()
    assert repair(["delegation", "code_execution"])["ok"]
    assert (home / "config.yaml").read_bytes() == before


def test_hermes_0_23_keeps_its_own_default_and_the_profile_untouched(hermes):
    home, mods, original = hermes
    _engine_default(mods, 250)
    assert repair(["delegation", "code_execution"])["ok"]
    assert "delegation" not in _config(home)


@pytest.mark.parametrize("managed", ["delegation", "delegation.max_iterations"])
def test_a_managed_cap_is_not_written(hermes, managed):
    home, mods, original = hermes
    _engine_default(mods, None)
    mods["hermes_cli.managed_scope"].is_key_managed = lambda key: key == managed
    assert repair(["delegation", "code_execution"])["ok"]
    assert "delegation" not in _config(home)


def test_an_unexpected_delegation_value_is_left_alone(hermes):
    home, mods, original = hermes
    _engine_default(mods, None)
    _write_config(home, {**original, "delegation": "custom"})
    assert repair(["delegation", "code_execution"])["ok"]
    assert _config(home)["delegation"] == "custom"


def test_no_profile_config_gets_no_cap_file(hermes):
    from core.hermes_api_tools_worker import keep_delegation_iteration_cap

    home, mods, _ = hermes
    _engine_default(mods, None)
    (home / "config.yaml").unlink()
    keep_delegation_iteration_cap(home / "config.yaml", [home / "config.yaml", home / ".env"])
    assert not (home / "config.yaml").exists()


def test_an_edit_made_meanwhile_is_kept_and_the_next_run_adds_the_cap(hermes):
    from core.hermes_api_tools_worker import keep_delegation_iteration_cap

    home, mods, original = hermes
    _engine_default(mods, None)
    load = mods["hermes_cli.config"].require_readable_config_before_write

    def edited_meanwhile(path):
        data = load(path)
        _write_config(home, {**data, "model": {"default": "otro", "provider": "fixture"}})
        return data

    mods["hermes_cli.config"].require_readable_config_before_write = edited_meanwhile
    deps = [home / "config.yaml", home / ".env"]
    keep_delegation_iteration_cap(home / "config.yaml", deps)
    assert _config(home)["model"]["default"] == "otro"
    assert "delegation" not in _config(home)
    mods["hermes_cli.config"].require_readable_config_before_write = load
    keep_delegation_iteration_cap(home / "config.yaml", deps)
    assert _config(home)["delegation"] == {"max_iterations": 250}
    assert _config(home)["model"]["default"] == "otro"


def test_a_failing_cap_step_never_blocks_the_tool_policy(hermes):
    home, mods, _ = hermes
    _engine_default(mods, None)

    def broken(key):
        if key.startswith("delegation"):
            raise RuntimeError("unexpected Hermes API")
        return False

    mods["hermes_cli.managed_scope"].is_key_managed = broken
    result = repair(["delegation", "code_execution"])
    assert result["ok"]
    assert "delegation" not in _config(home)


# Hermes 1.0 lets a profile widen the skill index (60 characters in 0.23.3 and by default): Iris
# widens it so the model reads the whole description of iris-os.


def test_hermes_1_0_profile_gets_a_skill_index_wide_enough_for_iris_os(hermes):
    from pathlib import Path

    from core.hermes_api_tools_worker import SKILL_INDEX_DESC_LIMIT

    home, mods, original = hermes
    _engine_default(mods, None, {"index_desc_limit": 60})
    _write_config(home, {**original, "skills": {"external_dirs": ["keep"]}})
    assert repair(["delegation", "code_execution"])["ok"]
    assert _config(home)["skills"] == {"external_dirs": ["keep"], "index_desc_limit": SKILL_INDEX_DESC_LIMIT}
    skill = (Path(__file__).resolve().parents[1] / ".hermes/skills/iris-os/SKILL.md").read_text("utf-8")
    description = yaml.safe_load(skill.split("---")[1])["description"]
    assert 60 < len(description) <= SKILL_INDEX_DESC_LIMIT <= 1024  # Hermes clamps to 60..1024


def test_the_skill_index_width_is_written_before_the_gateway_starts_too(hermes):
    from core.hermes_api_tools_worker import connectors_only

    home, mods, _ = hermes
    _engine_default(mods, None, {"index_desc_limit": 60})
    assert connectors_only(["connections"])["ok"]
    assert _config(home)["skills"] == {"index_desc_limit": 480}
    assert "nous" not in _config(home)  # nous.guest has its own start step


@pytest.mark.parametrize("value", [60, 200, None, "120"])
def test_a_skill_index_width_the_person_chose_is_kept(hermes, value):
    home, mods, original = hermes
    _engine_default(mods, None, {"index_desc_limit": 60})
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]}, "nous": {"guest": False},
                         "delegation": {"max_iterations": 250}, "skills": {"index_desc_limit": value}})
    before = (home / "config.yaml").read_bytes()
    assert repair(["delegation", "code_execution"])["ok"]
    assert (home / "config.yaml").read_bytes() == before


def test_an_engine_without_the_setting_gets_no_skill_index_width(hermes):
    home, mods, _ = hermes
    _engine_default(mods, 250)
    assert repair(["delegation", "code_execution"])["ok"]
    assert "skills" not in _config(home)


def test_a_managed_skill_index_width_is_not_written(hermes):
    home, mods, _ = hermes
    _engine_default(mods, None, {"index_desc_limit": 60})
    mods["hermes_cli.managed_scope"].is_key_managed = lambda key: key == "skills.index_desc_limit"
    assert repair(["delegation", "code_execution"])["ok"]
    assert "skills" not in _config(home)
    assert _config(home)["delegation"] == {"max_iterations": 250}  # each step on its own


# ── Permisos' blocks in agent.disabled_toolsets (every surface of the engine) ──


OFF = ["delegation", "code_execution"]


def _owned(home):
    import json

    path = home / "iris-permission-blocks.json"
    return json.loads(path.read_text("utf-8"))["owned"] if path.exists() else None


def test_a_permission_block_is_added_and_removed_keeping_the_users_own(hermes):
    home, _, original = hermes
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file", "terminal", "web"]}})
    result = repair(OFF, ["file"])
    assert result["ok"] and result["blocked"] == ["file"]
    after = _config(home)
    assert after["agent"]["disabled_toolsets"] == ["memory", "file"]
    # The name stays selected: Hermes drops it while blocked, and it comes back when unblocked.
    assert after["platform_toolsets"]["api_server"] == ["file", "terminal", "web"]
    assert _owned(home) == ["file"]

    result = repair(OFF, [])
    assert result["ok"] and result["blocked"] == []
    after = _config(home)
    assert after["agent"]["disabled_toolsets"] == ["memory"]
    assert after["platform_toolsets"]["api_server"] == ["file", "terminal", "web"]
    assert _owned(home) == []


def test_a_block_the_user_wrote_is_never_taken_over(hermes):
    home, _, original = hermes
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]}})
    assert repair(OFF, ["memory"])["ok"]
    assert _config(home)["agent"]["disabled_toolsets"] == ["memory"]
    assert _owned(home) in (None, [])
    assert repair(OFF, [])["ok"]
    assert _config(home)["agent"]["disabled_toolsets"] == ["memory"]  # still the user's


def test_the_last_block_removed_leaves_no_empty_agent_section(hermes):
    home, _, original = hermes
    config = {key: value for key, value in original.items() if key != "agent"}
    _write_config(home, {**config, "platform_toolsets": {"api_server": ["file", "web"]}})
    assert repair(OFF, ["web"])["ok"]
    assert _config(home)["agent"] == {"disabled_toolsets": ["web"]}
    assert repair(OFF, [])["ok"]
    assert "agent" not in _config(home)


def test_every_mcp_server_is_blocked_by_name(hermes):
    home, _, original = hermes
    servers = {"github": {"command": "gh-mcp"}, "notas": {"url": "http://127.0.0.1:9000"}}
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]}, "mcp_servers": servers})
    result = repair(OFF, ["mcp:*"])
    assert result["ok"] and result["blocked"] == ["github", "notas"]
    assert _config(home)["agent"]["disabled_toolsets"] == ["memory", "github", "notas"]
    assert _config(home)["mcp_servers"] == servers  # the servers themselves are untouched


def test_a_managed_disabled_list_is_never_overwritten(hermes):
    home, mods, original = hermes
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]}, "nous": {"guest": False}})
    mods["hermes_cli.managed_scope"].is_key_managed = lambda key: key == "agent.disabled_toolsets"
    before = (home / "config.yaml").read_bytes()
    assert not repair(OFF, ["terminal"])["ok"]
    assert (home / "config.yaml").read_bytes() == before


def test_an_agent_section_that_is_not_a_mapping_fails_closed(hermes):
    home, _, original = hermes
    _write_config(home, {**original, "agent": "custom", "platform_toolsets": {"api_server": ["file"]},
                         "nous": {"guest": False}})
    before = (home / "config.yaml").read_bytes()
    assert not repair(OFF, ["terminal"])["ok"]
    assert (home / "config.yaml").read_bytes() == before


def test_a_composite_holding_blocked_tools_is_expanded_for_the_api_server(hermes):
    home, mods, original = hermes
    plain = mods["toolsets"].resolve_toolset
    mods["toolsets"].resolve_toolset = lambda name: (
        {"terminal", "read_file"} if name == "debugging" else plain(name))
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["debugging", "web"]}})
    result = repair(OFF, ["file"])
    assert result["ok"]
    # «debugging» would keep read_file on the api_server: only its unblocked part stays.
    assert _config(home)["platform_toolsets"]["api_server"] == ["terminal", "web"]


def test_a_block_that_cannot_hold_is_not_reported_as_applied(hermes):
    home, mods, original = hermes
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file", "web"]}})
    plain = mods["hermes_cli.tools_config"]._get_platform_tools
    # An engine that ignores the list: the block never takes effect, so no verified policy.
    mods["hermes_cli.tools_config"]._get_platform_tools = lambda cfg, platform, **kw: plain(
        {**cfg, "agent": {}}, platform, **kw)
    assert not repair(OFF, ["web"])["ok"]


def test_removing_the_last_block_works_with_an_engine_without_the_deleting_writer(hermes):
    home, mods, original = hermes
    del mods["hermes_cli.config"].atomic_config_replace
    config = {key: value for key, value in original.items() if key != "agent"}
    _write_config(home, {**config, "platform_toolsets": {"api_server": ["file", "web"]}})
    assert repair(OFF, ["web"])["ok"]
    assert repair(OFF, [])["ok"]
    assert _config(home)["agent"] == {"disabled_toolsets": []}  # same effect, no key dropped
    assert _owned(home) == []


# ── Nous' hosted connectors (Permisos «Conectores en la nube», 2026-12-09) ──


def _ledger(home):
    import json

    path = home / "iris-permission-blocks.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


@pytest.fixture
def connectors(hermes):
    """The worker fixture, with the engine's ``connections`` toolset (``manage_connections``)."""
    home, mods, original = hermes
    plain = mods["toolsets"].resolve_toolset
    mods["toolsets"].resolve_toolset = lambda name: {"manage_connections"} if name == "connections" else plain(name)
    base = {**original, "platform_toolsets": {"api_server": ["file", "web"]}, "nous": {"guest": False}}
    _write_config(home, base)
    return home, mods, base


def test_blocked_connectors_are_switched_off_and_the_change_is_recorded(connectors):
    home, _, base = connectors
    result = repair(OFF, ["connections"])
    assert result["ok"] and result["connectors"] == "off"
    after = _config(home)
    assert after["tools"] == {"connectors": {"enabled": False}}
    assert after["agent"]["disabled_toolsets"] == ["memory", "connections"]
    assert {key: after[key] for key in base} == {**base, "agent": after["agent"]}  # nothing else changed
    ledger = _ledger(home)
    assert ledger["connectors"] == {"wrote": False, "before": None}  # unset before Iris
    assert ledger["owned"] == ["connections"]
    assert (home / ".iris-config.lock").exists()  # the wizard's lock guards the ledger


def test_allowing_connectors_undoes_exactly_what_iris_wrote(connectors):
    home, _, _ = connectors
    assert repair(OFF, ["connections"])["ok"]
    result = repair(OFF, [])
    assert result["ok"] and result["connectors"] == "restored"
    after = _config(home)
    assert after["tools"] == {"connectors": {"enabled": True}}  # unset before: Hermes' own default
    assert after["agent"]["disabled_toolsets"] == ["memory"]  # the user's own entry stays
    assert "connectors" not in _ledger(home) and _ledger(home)["owned"] == []
    assert repair(OFF, [])["connectors"] == "unchanged"  # nothing left to undo


def test_an_explicit_true_is_turned_off_and_put_back_with_its_neighbours(connectors):
    home, _, base = connectors
    _write_config(home, {**base, "tools": {"connectors": {"enabled": "yes", "note": "keep"}, "other": 1}})
    assert repair(OFF, ["connections"])["connectors"] == "off"
    assert _config(home)["tools"] == {"connectors": {"enabled": False, "note": "keep"}, "other": 1}
    assert _ledger(home)["connectors"] == {"wrote": False, "before": "yes"}
    assert repair(OFF, [])["connectors"] == "restored"
    assert _config(home)["tools"] == {"connectors": {"enabled": "yes", "note": "keep"}, "other": 1}


def test_the_short_boolean_form_is_handled_like_hermes_reads_it(connectors):
    home, _, base = connectors
    _write_config(home, {**base, "tools": {"connectors": True}})
    assert repair(OFF, ["connections"])["connectors"] == "off"
    assert _config(home)["tools"] == {"connectors": {"enabled": False}}
    assert repair(OFF, [])["connectors"] == "restored"
    assert _config(home)["tools"] == {"connectors": {"enabled": True}}


@pytest.mark.parametrize("value", [False, "off", 0])
def test_a_false_the_person_wrote_is_never_taken_over(connectors, value):
    home, _, base = connectors
    _write_config(home, {**base, "tools": {"connectors": {"enabled": value}}})
    assert repair(OFF, ["connections"])["connectors"] == "unchanged"
    assert "connectors" not in _ledger(home)
    assert repair(OFF, [])["connectors"] == "unchanged"
    assert _config(home)["tools"] == {"connectors": {"enabled": value}}  # still the person's


def test_a_value_changed_after_iris_wrote_false_is_the_persons(connectors):
    home, _, _ = connectors
    assert repair(OFF, ["connections"])["ok"]
    config = _config(home)
    config["tools"]["connectors"]["enabled"] = True  # edited by hand while blocked
    _write_config(home, config)
    assert repair(OFF, ["connections"])["connectors"] == "off"  # blocked: enforced again
    assert _ledger(home)["connectors"] == {"wrote": False, "before": True}
    config = _config(home)
    config["tools"]["connectors"]["enabled"] = 1  # edited again, then allowed
    _write_config(home, config)
    assert repair(OFF, [])["connectors"] == "unchanged"
    assert _config(home)["tools"]["connectors"]["enabled"] == 1 and "connectors" not in _ledger(home)


@pytest.mark.parametrize("managed_key", ["tools.connectors.enabled", "tools.connectors"])
def test_a_managed_connectors_key_is_left_to_the_administrator(connectors, managed_key):
    home, mods, base = connectors
    mods["hermes_cli.managed_scope"].is_key_managed = lambda key: key == managed_key
    _write_config(home, {**base, "tools": {"connectors": {"enabled": True}}})
    result = repair(OFF, ["connections"])
    assert result["ok"] and result["connectors"] == "managed"
    assert _config(home)["tools"] == {"connectors": {"enabled": True}}
    assert "connections" in _config(home)["agent"]["disabled_toolsets"]  # the toolset lock still holds


def test_a_nix_managed_install_is_left_alone(connectors):
    from core.hermes_api_tools_worker import connectors_only

    home, mods, _ = connectors
    mods["hermes_cli.config"].is_managed = lambda: True
    before = (home / "config.yaml").read_bytes()
    assert connectors_only(["connections"]) == {"ok": True, "connectors": "managed"}
    assert (home / "config.yaml").read_bytes() == before


def test_an_unexpected_tools_section_is_left_alone_and_the_toolset_lock_holds(connectors):
    home, _, base = connectors
    _write_config(home, {**base, "tools": "custom"})
    result = repair(OFF, ["connections"])
    assert result["ok"] and result["connectors"] == "skipped"
    assert _config(home)["tools"] == "custom"
    assert "connections" in _config(home)["agent"]["disabled_toolsets"]


def test_a_failing_connectors_step_never_blocks_the_tool_policy(connectors):
    home, mods, _ = connectors

    def broken(key):
        if key.startswith("tools."):
            raise RuntimeError("unexpected engine API")
        return False

    mods["hermes_cli.managed_scope"].is_key_managed = broken
    result = repair(OFF, ["connections"])
    assert result["ok"] and result["connectors"] == "failed"
    assert "connections" in _config(home)["agent"]["disabled_toolsets"]


def test_no_profile_config_gets_no_connectors_file(connectors):
    from core.hermes_api_tools_worker import connectors_only

    home, _, _ = connectors
    (home / "config.yaml").unlink()
    assert connectors_only(["connections"]) == {"ok": True, "connectors": "absent"}
    assert not (home / "config.yaml").exists()


def test_the_start_step_switches_connectors_off_and_back_alone(connectors):
    from core.hermes_api_tools_worker import connectors_only

    home, _, base = connectors
    assert connectors_only(["connections", "terminal"]) == {"ok": True, "connectors": "off"}
    after = _config(home)
    assert after["tools"] == {"connectors": {"enabled": False}}
    assert after["agent"] == base["agent"]  # only the connectors switch: toolsets wait for the turn
    assert connectors_only([]) == {"ok": True, "connectors": "restored"}
    assert _config(home)["tools"] == {"connectors": {"enabled": True}}


def test_the_ledger_keeps_the_blocks_and_the_connectors_record_together(connectors):
    home, _, _ = connectors
    assert repair(OFF, ["connections", "web"])["ok"]
    assert _ledger(home)["owned"] == ["connections", "web"]
    assert _ledger(home)["connectors"]["wrote"] is False
    assert repair(OFF, ["connections"])["ok"]  # «web» allowed: the connectors record stays
    assert _ledger(home)["owned"] == ["connections"] and "connectors" in _ledger(home)
    assert _ledger(home)["schema"] == "iris.engine-blocks/v1"


def test_a_record_the_wizard_wrote_is_undone_by_the_worker(connectors):
    import json

    home, _, base = connectors
    _write_config(home, {**base, "tools": {"connectors": {"enabled": False}}})
    (home / "iris-permission-blocks.json").write_text(json.dumps(
        {"schema": "iris.engine-blocks/v1", "connectors": {"wrote": False, "before": None}}), "utf-8")
    assert repair(OFF, [])["connectors"] == "restored"
    assert _config(home)["tools"] == {"connectors": {"enabled": True}}


# ── MCP servers of enabled plugin packages (Agent Plugins v1, Hermes 0.23.3 and 1.0.0) ──

MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"  # hermes_cli/agent_plugins.py
PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"  # same file


def _package(folder, name, servers, *, native=False):
    """A package as ``hermes plugins install`` leaves it under <HERMES_HOME>/plugins/."""
    import json

    folder.mkdir(parents=True)
    (folder / "plugin.json").write_text(json.dumps({"$schema": PLUGIN_SCHEMA, "name": name, "version": "1.0.0",
                                                    "description": "fixture"}), "utf-8")
    if native:
        (folder / "plugin.yaml").write_text(f"name: {name}\n", "utf-8")
    (folder / "mcp.json").write_text(json.dumps({"$schema": MCP_SCHEMA, "mcpServers": servers}), "utf-8")


@pytest.fixture
def packages(hermes):
    home, mods, original = hermes
    root = home / "plugins"
    _package(root / "notas", "notas", {
        "Notas Locales": {"type": "stdio", "command": "${PLUGIN_ROOT}/bin/notas"},
        "busqueda_web": {"type": "streamable-http", "url": "https://mcp.example.test/mcp"},
    })
    _package(root / "herramientas" / "clima", "clima", {"clima": {"type": "stdio", "command": "clima"}})
    _package(root / "apagado", "apagado", {"apagado-srv": {"type": "stdio", "command": "x"}})
    _package(root / "sin-habilitar", "sin-habilitar", {"otro": {"type": "stdio", "command": "x"}})
    _package(root / "nativo", "nativo", {"nativo-srv": {"type": "stdio", "command": "x"}}, native=True)
    _package(root / "__pycache__", "notas", {"basura": {"type": "stdio", "command": "x"}})
    config = {
        **original,
        "platform_toolsets": {"api_server": ["file"]},
        "nous": {"guest": False},
        "mcp_servers": {"github": {"command": "gh-mcp"}},
        "plugins": {"enabled": ["notas", "herramientas/clima", "apagado", "nativo", "todavia-no"],
                    "disabled": ["apagado"]},
    }
    _write_config(home, config)
    return home, mods, config


def test_blocking_mcp_also_blocks_the_servers_of_enabled_plugin_packages(packages):
    home, _, config = packages
    result = repair(OFF, ["mcp:*"])
    assert result["ok"]
    # Server names become toolsets as Hermes names them (portable_mcp_server_name).
    assert result["blocked"] == ["busqueda_web", "clima", "github", "notas-locales"]
    assert _config(home)["agent"]["disabled_toolsets"] == ["memory", "busqueda_web", "clima", "github",
                                                           "notas-locales"]
    assert _config(home)["plugins"] == config["plugins"]  # the packages themselves are untouched
    # Allowing MCP again removes exactly those.
    assert repair(OFF, [])["ok"]
    assert _config(home)["agent"]["disabled_toolsets"] == ["memory"]


def test_a_change_in_an_enabled_package_makes_core_verify_again(packages):
    home, _, _ = packages
    files = repair(OFF, ["mcp:*"])["files"]
    assert str((home / "plugins" / "notas" / "mcp.json").resolve()) in files
    assert str((home / "plugins" / "herramientas" / "clima" / "mcp.json").resolve()) in files
    # Enabled but not installed yet: watched, so installing it later counts as a change.
    assert files[str((home / "plugins" / "todavia-no" / "mcp.json").resolve())] is None
    assert str((home / "plugins" / "sin-habilitar" / "mcp.json").resolve()) not in files


def test_servers_hermes_own_plugin_manager_loaded_are_blocked_too(packages):
    home, mods, _ = packages

    class Manager:
        def get_portable_mcp_servers(self):
            return {"de-proyecto": {"command": "x"}}

    mods["hermes_cli.plugins"].get_plugin_manager = Manager
    assert "de-proyecto" in repair(OFF, ["mcp:*"])["blocked"]


def test_plugin_servers_are_not_blocked_while_mcp_is_allowed(packages):
    home, _, _ = packages
    result = repair(OFF, ["terminal"])
    assert result["ok"] and result["blocked"] == ["terminal"]


def test_a_broken_package_never_breaks_the_policy(packages):
    home, _, _ = packages
    (home / "plugins" / "notas" / "mcp.json").write_text("{ no es json", "utf-8")
    (home / "plugins" / "herramientas" / "clima" / "plugin.json").write_text("[]", "utf-8")
    result = repair(OFF, ["mcp:*"])
    # «notas» has no readable server list; «clima» is still enabled by its key, and an unreadable
    # plugin.json keeps it blocked: an extra block costs nothing, a missing one leaves a server on.
    assert result["ok"] and result["blocked"] == ["clima", "github"]


@pytest.mark.parametrize(("server", "slug"), [
    ("Notas Locales", "notas-locales"), ("busqueda_web", "busqueda_web"), ("__x__", "x"), ("ñ", "plugin"),
])
def test_server_names_are_slugged_like_hermes_does(server, slug):
    from core.hermes_api_tools_worker import _server_slug

    assert _server_slug(server) == slug


def test_a_profile_without_plugins_has_no_plugin_servers(tmp_path):
    from core.hermes_api_tools_worker import plugin_mcp_servers

    assert plugin_mcp_servers(tmp_path, {}) == (set(), [])
    assert plugin_mcp_servers(tmp_path, {"plugins": {"enabled": "notas"}}) == (set(), [])


# ── Engine plugins Iris Store installed (core/engine_plugins.py, 2026-12-09) ──


def _plugin_record(home, rows):
    import json

    (home / "iris-engine-plugins.json").write_text(
        json.dumps({"schema": "iris.engine-plugins/v1", "plugins": rows}), "utf-8")


def test_the_toolsets_of_a_plugin_permisos_does_not_allow_are_blocked(hermes):
    home, _, original = hermes
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file"]}})
    _plugin_record(home, {
        "demo": {"allowed": False, "toolsets": ["demo_web"], "mcp_servers": ["demo-srv"]},
        "libre": {"allowed": True, "toolsets": ["libre_tools"]},
        "trampa": {"allowed": False, "toolsets": ["plugin:*", "mcp:*", ""]},
    })
    result = repair(OFF, ["plugin:*"])
    assert result["ok"] and result["blocked"] == ["demo-srv", "demo_web"]
    assert _config(home)["agent"]["disabled_toolsets"] == ["memory", "demo-srv", "demo_web"]
    # The record is a dependency: allowing the plugin later makes Core verify again.
    assert str((home / "iris-engine-plugins.json").resolve()) in result["files"]
    _plugin_record(home, {"demo": {"allowed": True, "toolsets": ["demo_web"], "mcp_servers": ["demo-srv"]}})
    assert repair(OFF, [])["ok"]
    assert _config(home)["agent"]["disabled_toolsets"] == ["memory"]


def test_a_plugin_record_never_blocks_the_engines_own_toolsets(hermes):
    from core.hermes_api_tools_worker import blocked_plugin_toolsets, wanted_blocks

    home, _, _ = hermes
    _plugin_record(home, {"demo": {"allowed": False, "toolsets": ["terminal", "demo_web"]}})
    assert blocked_plugin_toolsets(home, core={"terminal", "file"}) == {"demo_web"}
    assert "terminal" not in wanted_blocks(["plugin:*"], {}, None)
    assert wanted_blocks(["plugin:*"], {}, None) == set()  # no profile, nothing to read


# ── Computer use in Iris' chat: IRIS ships the driver, Permisos › «Control del equipo» blocks it ──


@pytest.fixture
def computer_use(hermes):
    home, mods, original = hermes
    plain = mods["toolsets"].resolve_toolset
    # As Hermes 1.0: a configurable toolset of its own that the api_server composite leaves out.
    mods["toolsets"].resolve_toolset = lambda name: {"computer_use"} if name == "computer_use" else plain(name)
    mods["hermes_cli.tools_config"].CONFIGURABLE_TOOLSETS = [
        (name, name, "") for name in ("web", "terminal", "file", "delegation", "code_execution", "computer_use")]
    return home, mods, original


def test_the_chat_lists_computer_use_once_and_keeps_the_rest(computer_use):
    home, _, original = computer_use
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file", "terminal", "web"],
                                                           "telegram": ["delegation"]}})
    assert repair(OFF, [])["ok"]
    after = _config(home)
    assert after["platform_toolsets"] == {"api_server": ["computer_use", "file", "terminal", "web"],
                                          "telegram": ["delegation"]}
    assert after["agent"]["disabled_toolsets"] == ["memory"]
    before = (home / "config.yaml").read_bytes()
    assert repair(OFF, [])["ok"]
    assert (home / "config.yaml").read_bytes() == before  # listed: nothing more to write


def test_a_composite_profile_gets_computer_use_without_the_forbidden_tools(computer_use):
    home, _, _ = computer_use
    assert repair(OFF, [])["ok"]  # the fixture's api_server is ["all"]
    listed = _config(home)["platform_toolsets"]["api_server"]
    assert "computer_use" in listed and "file" in listed
    assert not set(listed) & {"all", "delegation", "code_execution"}


def test_blocking_control_del_equipo_keeps_it_listed_and_switched_off(computer_use):
    home, mods, original = computer_use
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file", "web"]}})
    result = repair(OFF, ["computer_use"])
    assert result["ok"] and result["blocked"] == ["computer_use"]
    after = _config(home)
    assert after["agent"]["disabled_toolsets"] == ["memory", "computer_use"]
    assert "computer_use" in after["platform_toolsets"]["api_server"]
    selected = mods["hermes_cli.tools_config"]._get_platform_tools(after, "api_server")
    assert "computer_use" not in selected  # what the chat gets while «Bloquear» holds

    assert repair(OFF, [])["ok"]  # «Preguntar» again
    after = _config(home)
    assert after["agent"]["disabled_toolsets"] == ["memory"]
    assert "computer_use" in mods["hermes_cli.tools_config"]._get_platform_tools(after, "api_server")


def test_a_managed_tool_list_is_left_to_the_administrator(computer_use):
    home, mods, original = computer_use
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file", "web"]}})
    mods["hermes_cli.managed_scope"].is_key_managed = lambda key: key == "platform_toolsets.api_server"
    assert repair(OFF, [])["ok"]
    assert _config(home)["platform_toolsets"]["api_server"] == ["file", "web"]


def test_an_engine_without_computer_use_gets_no_entry(hermes):
    home, _, original = hermes
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file", "web"]}})
    assert repair(OFF, [])["ok"]
    assert _config(home)["platform_toolsets"]["api_server"] == ["file", "web"]


def test_a_failed_listing_never_fails_the_permission_policy(computer_use):
    home, mods, original = computer_use
    _write_config(home, {**original, "platform_toolsets": {"api_server": ["file", "web"]}})
    plain = mods["hermes_cli.tools_config"]._get_platform_tools
    # An engine that ignores the name: the chat simply goes without computer use.
    mods["hermes_cli.tools_config"]._get_platform_tools = lambda cfg, platform, **kw: plain(cfg, platform, **kw) - {
        "computer_use"}
    assert repair(OFF, ["web"])["ok"]
    assert _config(home)["agent"]["disabled_toolsets"] == ["memory", "web"]


# The engine's own install commands stay out of the AI's terminal (2026-12-28): IRIS installs a skill
# or an MCP server after a Windows box (core.skill_installs).


def _approvals(mods):
    mods["hermes_cli.config"].DEFAULT_CONFIG = {"delegation": {"max_iterations": 250}, "skills": {},
                                                "approvals": {"mode": "smart", "deny": []}}


def test_the_install_commands_join_the_persons_own_rules_and_the_mode_stays(hermes):
    from core.hermes_api_tools_worker import INSTALL_COMMANDS_OFF

    home, mods, original = hermes
    _approvals(mods)
    _write_config(home, {**original, "approvals": {"mode": "off", "timeout": 9, "deny": ["*format c:*", INSTALL_COMMANDS_OFF[0]]}})
    assert repair(["delegation", "code_execution"])["ok"]
    assert _config(home)["approvals"] == {"mode": "off", "timeout": 9, "deny": [
        "*format c:*", INSTALL_COMMANDS_OFF[0], *INSTALL_COMMANDS_OFF[1:]]}
    before = (home / "config.yaml").read_bytes()
    assert repair(["delegation", "code_execution"])["ok"]
    assert (home / "config.yaml").read_bytes() == before


def test_the_install_commands_are_kept_out_before_the_gateway_starts_too(hermes):
    from core.hermes_api_tools_worker import INSTALL_COMMANDS_OFF, connectors_only

    home, mods, _ = hermes
    _approvals(mods)
    assert connectors_only(["connections"])["ok"]
    assert _config(home)["approvals"] == {"deny": [*INSTALL_COMMANDS_OFF]}


@pytest.mark.parametrize("approvals", ["texto", {"deny": "una regla"}, {"deny": {"a": 1}}])
def test_a_profile_iris_does_not_understand_keeps_its_approvals(hermes, approvals):
    home, mods, original = hermes
    _approvals(mods)
    _write_config(home, {**original, "approvals": approvals})
    assert repair(["delegation", "code_execution"])["ok"]
    assert _config(home)["approvals"] == approvals


def test_an_engine_without_that_list_and_a_managed_one_are_left_alone(hermes):
    home, mods, _ = hermes
    _engine_default(mods, 250)
    assert repair(["delegation", "code_execution"])["ok"]
    assert "approvals" not in _config(home)
    _approvals(mods)
    mods["hermes_cli.managed_scope"].is_key_managed = lambda key: key == "approvals.deny"
    assert repair(["delegation", "code_execution"])["ok"]
    assert "approvals" not in _config(home)
