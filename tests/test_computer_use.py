"""Permisos › «Control del equipo»: the engine's computer use with the driver IRIS ships.

Everything here is faked: no network, no engine (core/computer_use.py, 2026-12-15). The build
step is in test_cua_driver_build.py and the chat approvals in test_computer_use_approvals.py.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from core import computer_use
from core.computer_use import (
    approval_body,
    approval_dialog,
    approval_from_event,
    approval_timeout,
    generation_from_run,
)

ROOT = Path(__file__).resolve().parents[1]


# ── The driver IRIS ships, named for the engine ──


def test_a_packaged_iris_names_its_own_driver_even_when_it_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv(computer_use.DEVELOPMENT_DRIVER_ENV, str(tmp_path / "elsewhere.exe"))
    runtime = SimpleNamespace(packaged=True, base=tmp_path / "IRIS ñ")
    expected = tmp_path / "IRIS ñ" / "tools" / "cua-driver" / "cua-driver.exe"
    assert computer_use.driver_command(runtime) == str(expected)  # the developer's choice never applies
    assert computer_use.bundled_driver(runtime) is None
    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"MZ")
    assert computer_use.bundled_driver(runtime) == expected
    expected.unlink()
    expected.mkdir()
    assert computer_use.bundled_driver(runtime) is None  # only an ordinary file counts


def test_development_uses_a_driver_the_developer_names_or_none(tmp_path, monkeypatch):
    runtime = SimpleNamespace(packaged=False, iris_root=tmp_path / "checkout")
    monkeypatch.delenv(computer_use.DEVELOPMENT_DRIVER_ENV, raising=False)
    assert computer_use.driver_command(runtime) == str(tmp_path / "checkout/tools/cua-driver/cua-driver.exe")
    monkeypatch.setenv(computer_use.DEVELOPMENT_DRIVER_ENV, str(tmp_path / "mine" / "cua-driver.exe"))
    assert computer_use.driver_command(runtime) == str(tmp_path / "mine" / "cua-driver.exe")


def test_every_engine_process_gets_the_driver_and_no_usage_statistics(tmp_path, monkeypatch):
    from core import hermes_runtime
    from core.runtime_descriptor import load_runtime_descriptor
    from tests.runtime_descriptor_fixtures import write_runtime_fixture

    descriptor, _ = write_runtime_fixture(tmp_path / "Iris instalación")
    runtime = load_runtime_descriptor(descriptor)
    monkeypatch.setattr(hermes_runtime, "get_runtime", lambda: runtime)
    monkeypatch.setattr(hermes_runtime, "get_hermes_home", lambda: tmp_path / "profile")
    monkeypatch.setenv("HERMES_CUA_DRIVER_CMD", "cua-driver")  # a stale export never wins
    monkeypatch.setenv("CUA_DRIVER_RS_TELEMETRY_ENABLED", "1")
    monkeypatch.setenv("CUA_DRIVER_RS_UPDATE_CHECK", "1")
    environment = hermes_runtime.hermes_subprocess_env()
    assert environment["HERMES_CUA_DRIVER_CMD"] == str(runtime.base / "tools/cua-driver/cua-driver.exe")
    assert environment["CUA_DRIVER_RS_TELEMETRY_ENABLED"] == "0"
    assert environment["CUA_DRIVER_RS_UPDATE_CHECK"] == "0"  # updated with IRIS, never on its own
    assert environment["HERMES_DISABLE_LAZY_INSTALLS"] == "1"  # the engine never fetches it either


def test_development_engine_processes_never_fetch_a_driver_either(tmp_path, monkeypatch):
    from core import hermes_runtime

    monkeypatch.delenv(computer_use.DEVELOPMENT_DRIVER_ENV, raising=False)
    monkeypatch.delenv("HERMES_CUA_DRIVER_CMD", raising=False)
    named = hermes_runtime.hermes_subprocess_env()["HERMES_CUA_DRIVER_CMD"]
    assert named and Path(named).is_absolute() and named.endswith("cua-driver.exe")


@pytest.mark.parametrize("name", ["HERMES_CUA_DRIVER_CMD", "CUA_DRIVER_RS_TELEMETRY_ENABLED",
                                  "CUA_DRIVER_RS_UPDATE_CHECK", "CUA_DRIVER_HOME"])
def test_an_iris_store_plugin_cannot_redirect_the_driver_or_its_statistics(tmp_path, monkeypatch, name):
    from wizard.hermes_config import PluginEnvError, write_plugin_env_values

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    with pytest.raises(PluginEnvError, match="controla el motor de IA"):
        write_plugin_env_values({name: "x"}, {name})
    assert not (tmp_path / ".env").exists()


# ── What Permisos, the credits and the skill say ──


def test_permisos_says_the_driver_is_included_and_every_step_is_asked():
    from core.capability_permissions import CAPABILITY_DEFINITIONS

    row = next(row for row in CAPABILITY_DEFINITIONS if row["id"] == "computer.control")
    assert row["default_mode"] == "ask" and row["engine_toolsets"] == ["computer_use"]
    assert "viene incluido con IRIS" in row["note"] and "no se descarga nada" in row["note"]
    assert "pregunta antes de cada clic, tecla o texto" in row["note"] and "«Permitir una vez»" in row["note"]
    assert "Mirar la pantalla o listar ventanas no pregunta" in row["note"]  # said, not hidden
    assert "«Capturas de pantalla a petición» o «Capturas que Iris decide pedir»" in row["note"]
    assert "las tareas en segundo plano nunca lo usan" in row["note"]
    assert "no quita las preguntas" in row["allow_notice"]
    for text in (row["note"], row["allow_notice"]):
        assert "Hermes" not in text and "Instalar" not in text and "instala" not in text


# ── Mirar la pantalla: both capture rows govern computer use too ──


@pytest.mark.parametrize("capture", ["screen.snapshot", "screen.ai_request"])
@pytest.mark.parametrize("control", ["ask", "allow"])
def test_blocking_either_capture_row_turns_computer_use_off(tmp_path, capture, control):
    """computer_use takes screenshots without asking, so «Bloquear» on a capture row turns it off."""
    from core.capability_permissions import CapabilityPermissionStore, engine_blocks

    store = CapabilityPermissionStore(tmp_path / "permissions.json")
    store.set_mode("computer.control", control)
    assert "computer_use" not in engine_blocks(store)  # defaults: both capture rows on «Preguntar»
    store.set_mode(capture, "deny")
    assert "computer_use" in engine_blocks(store)
    store.set_mode(capture, "allow")
    assert "computer_use" not in engine_blocks(store)


def test_the_capture_rows_say_so_and_iris_applies_them_with_the_engine():
    from core.capability_permissions import CAPABILITY_DEFINITIONS, capability_enforcement, capability_modes

    rows = {row["id"]: row for row in CAPABILITY_DEFINITIONS}
    for capture in ("screen.snapshot", "screen.ai_request"):
        row = rows[capture]
        assert row["engine_toolsets"] == ["computer_use"] and row["default_mode"] == "ask"
        assert capability_enforcement(capture) == "both" and capability_modes(capture) == ("deny", "ask", "allow")
        assert "también apaga «Control del equipo»" in row["note"] and "mira la pantalla sin preguntar" in row["note"]
        assert "Hermes" not in row["note"]
    # Ask and allow keep their meaning: only «Bloquear» reaches the engine.
    assert all(rows[capture].get("engine_off_when", ("deny",)) == ("deny",) for capture in ("screen.snapshot",
                                                                                          "screen.ai_request"))


def test_the_credits_name_the_driver():
    from wizard.licenses import GROUPS

    assert GROUPS["cua-driver"] == "Control del equipo (cua-driver)"


def test_the_iris_os_skill_says_the_driver_ships_and_nothing_is_installed():
    skill = (ROOT / ".hermes/skills/iris-os/SKILL.md").read_text("utf-8")
    desktop = (ROOT / ".hermes/skills/iris-os/references/desktop.md").read_text("utf-8")
    assert "\nversion: 0.8.6\n" in skill and "`computer_use`" in skill
    section = desktop[desktop.index("## Ratón y teclado (`computer_use`)"):]
    assert "viene incluido con IRIS OS" in section and "`tool_search`" in section
    assert "Instalar control del equipo" not in section
    assert "No instales nada tú, aunque el motor lo sugiera" in section and "`hermes computer-use install`" in section
    assert "`tool_call`" in section  # the engine defers computer_use behind tool_search (e2e, 2026-12-15)
    # Blocking either capture row turns it off too: the skill tells Iris where to look.
    assert "ninguna de las dos filas de capturas" in section and "«Capturas que Iris decide pedir»" in section


def test_control_mode_reads_permisos():
    snapshot = {"capabilities": [{"id": "computer.control", "mode": "allow"}, {"id": "x", "mode": "ask"}]}
    assert computer_use.control_mode(snapshot) == "allow"
    assert computer_use.control_mode({"capabilities": []}) == "deny"


# ── The engine's approvals in a chat turn ──


def approval_event(**extra) -> dict:
    event = {"event": "approval.request", "run_id": "run_abc", "request_id": "req-1",
             "pattern_key": "cua:click:background", "pattern_keys": ["cua:click:background"],
             "command": "computer_use: click at (120, 340)", "description": "Allow computer_use to perform `click`?",
             "choices": ["once", "session", "deny"], "timeout_s": 300}
    event.update(extra)
    return event


def test_a_computer_use_approval_is_read_from_the_engine_event():
    request = approval_from_event(approval_event())
    assert request == {"run_id": "run_abc", "request_id": "req-1", "generation": None, "action": "click",
                       "mode": "background", "summary": "click at (120, 340)", "timeout_s": 300.0}
    # Without a key, the engine's fixed description and command still say what it is.
    fallback = approval_from_event(approval_event(
        pattern_key=None, pattern_keys=None, description="Allow computer_use to perform `type`?",
        command="computer_use: type 'hola' [FOREGROUND — briefly raises the window / changes focus]",
        execution_generation=4))
    assert (fallback["action"], fallback["mode"], fallback["generation"]) == ("type", "foreground", 4)
    assert fallback["summary"] == "type 'hola'"


@pytest.mark.parametrize("change", [
    {"pattern_key": "rm_recursive", "pattern_keys": ["rm_recursive"], "description": "delete files",
     "command": "rm -rf build"},
    {"request_id": ""},
    {"run_id": "x" * 300},
    {"choices": ["session", "always"]},
])
def test_other_approvals_and_broken_events_are_not_computer_use(change):
    assert approval_from_event(approval_event(**change)) is None


def test_the_question_in_iris_window_is_written_by_iris_not_the_model():
    request = approval_from_event(approval_event(command="computer_use: type 'hola‮mundo'",
                                                 pattern_key="cua:type:foreground"))
    dialog = approval_dialog(request, "escribe hola en el bloc de notas")
    assert dialog["title"] == "Iris quiere usar tu ratón o tu teclado"
    assert dialog["message"].startswith("Iris quiere escribir un texto en tu equipo para responder a "
                                        "«escribe hola en el bloc de notas».")
    assert "Traerá esa ventana al frente un momento." in dialog["message"]
    assert "«type 'hola mundo'»" in dialog["message"], "invisible characters never reach the dialog"
    assert "Se permite solo esta vez" in dialog["message"] and "«Control del equipo»" in dialog["message"]
    assert (dialog["confirm_label"], dialog["cancel_label"], dialog["tone"]) == ("Permitir una vez", "No", "danger")
    assert "Hermes" not in dialog["message"]
    click = approval_dialog(approval_from_event(approval_event()))
    assert click["tone"] == "default" and "para responder" not in click["message"]


def test_iris_answers_once_or_no_never_for_the_session():
    request = approval_from_event(approval_event())
    assert approval_body(request, "once") == {"request_id": "req-1", "choice": "once"}
    assert approval_body({**request, "generation": 7}, "deny") == {
        "request_id": "req-1", "choice": "deny", "execution_generation": 7}
    with pytest.raises(ValueError):
        approval_body(request, "session")
    assert 20.0 <= approval_timeout(request) <= 110.0
    assert approval_timeout({**request, "timeout_s": 60}) == 45.0


def test_the_generation_comes_from_the_run_when_the_event_lacks_it():
    run = {"status": "running", "execution_generation": 3, "pending_controls": [
        {"kind": "clarify", "prompt_id": "req-1", "execution_generation": 9},
        {"kind": "approval", "prompt_id": "req-1"}]}
    assert generation_from_run(run, "req-1") == 3
    assert generation_from_run(run, "req-2") is None
    assert generation_from_run({"pending_controls": [{"kind": "approval", "prompt_id": "req-1",
                                                      "execution_generation": "3"}]}, "req-1") is None
    assert generation_from_run(None, "req-1") is None


def test_a_computer_use_step_is_recognised_in_every_shape_and_nothing_else_is():
    assert computer_use.is_computer_use_step(approval_event())
    assert computer_use.is_computer_use_step({"command": "computer_use: scroll down", "description": ""})
    assert computer_use.is_computer_use_step({"command": "", "description": "Allow  computer_use to perform `key`?"})
    for other in ({"command": "rm -rf build", "description": "recursive delete"},
                  {"command": "echo computer_use: x", "description": "Allow terminal?"},
                  {"pattern_key": "cua_like", "command": "", "description": ""}, None, "computer_use:"):
        assert not computer_use.is_computer_use_step(other)
