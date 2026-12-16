"""Gemini models Google retired (owner decision 2026-12-09): every place moves to Gemini 3.8 Flash,
and the person is told once in the Bandeja.

The worker step runs against a small fake engine: the catalog lists Gemini 3.8 Flash for the
Gemini API (bare id) and for OpenRouter (``google/`` id), never for Vercel AI Gateway or Kilo Code.
"""

from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stdout
from types import ModuleType, SimpleNamespace

import pytest
import yaml
from fastapi import HTTPException

from core import hermes_api_tools, hermes_api_tools_worker as worker
from core import model_selection as ms
from core import retired_models
from core.inbox_api import InboxService
from core.inbox_contracts import InboxItem
from core.system_notices import SystemNoticeStore

CATALOG = {
    "gemini": ["gemini-3.8-flash", "gemini-4-neon", "gemini-3.1-pro-preview", "gemini-3.6-flash"],
    "openrouter": [],  # OpenRouter's ids come from OPENROUTER_MODELS, as in Hermes 1.0.0
    "ai-gateway": ["google/gemini-3.1-pro-preview", "google/gemini-3-flash"],
    "kilocode": ["google/gemini-3-pro-preview"],
    "vertex": ["google/gemini-3.8-flash"],
}
ALIASES = {"google": "gemini", "google-gemini": "gemini", "google-ai-studio": "gemini", "vercel": "ai-gateway"}
OWNER_TEXT = "Cambié tu modelo a Gemini 3.8 Flash porque Google retiró el anterior (Gemini 2.5 Flash)."


@pytest.fixture
def engine(monkeypatch, tmp_path):
    """A Hermes home with a fake engine (config writer, managed scope, model catalog)."""
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    monkeypatch.delenv("HERMES_MANAGED_DIR", raising=False)
    monkeypatch.setattr(worker, "_catalogs", {})
    monkeypatch.setattr(worker, "_provider_entries", {})
    monkeypatch.setattr(worker, "_engine_root", None)
    managed: set[str] = set()
    state = {"managed": False, "writes": 0}

    def load(path, **kwargs):
        return yaml.safe_load(path.read_text("utf-8")) or {}

    def write(path, data):
        state["writes"] += 1
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), "utf-8")

    objects = {
        "hermes_cli": {},
        "hermes_cli.managed_scope": {"_DEFAULT_MANAGED_DIR": tmp_path / "managed",
                                     "is_key_managed": lambda key: key in managed},
        "hermes_cli.config": {"atomic_config_write": write, "is_managed": lambda: state["managed"],
                              "require_readable_config_before_write": load},
        "hermes_cli.models": {"static_catalog": lambda provider: list(CATALOG.get(provider, [])),
                              "normalize_provider": lambda name: ALIASES.get((name or "openrouter").strip().lower(),
                                                                             (name or "openrouter").strip().lower())},
        "hermes_cli.models_catalog_static": {"OPENROUTER_MODELS": [("google/gemini-3.8-flash", ""),
                                                                   ("anthropic/claude-sonnet-5.5", "")]},
        "providers": {"get_provider_profile": lambda name: None},
    }
    for name, attrs in objects.items():
        module = ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules["hermes_cli"].managed_scope = sys.modules["hermes_cli.managed_scope"]
    sys.modules["hermes_cli"].config = sys.modules["hermes_cli.config"]
    sys.modules["hermes_cli"].models = sys.modules["hermes_cli.models"]
    return SimpleNamespace(home=home, managed=managed, state=state, config=home / "config.yaml",
                           ledger=home / worker.LEDGER_NAME, iris=tmp_path / "iris")


def _write(engine, data):
    engine.config.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), "utf-8")


def _read(engine):
    return yaml.safe_load(engine.config.read_text("utf-8"))


def _run(engine):
    worker.keep_supported_gemini(engine.config, worker._profile_files(engine.home)[2])


QA33_GEMINI = {  # a QA33 profile set up with the wizard's Gemini card, plus every other place
    "model": {"default": "gemini-2.5-flash", "provider": "gemini"},
    "fallback_providers": [{"provider": "gemini", "model": "gemini-2.0-flash"},
                           {"provider": "anthropic", "model": "claude-sonnet-5.5"}],
    "fallback_model": {"provider": "google", "model": "models/gemini-1.5-pro"},
    "delegation": {"provider": "", "model": "gemini-2.5-pro",
                   "fallback_providers": [{"provider": "gemini", "model": "gemini-2.5-flash-lite-preview-06-17"}]},
    "auxiliary": {"vision": {"provider": "auto", "model": "gemini/gemini-2.5-flash", "timeout": 120},
                  "compression": {"provider": "gemini", "model": "gemini-2.0-flash-lite-001"},
                  "title_generation": {"provider": "auto", "model": ""}},
    "cron": {"model_provider": "", "model": "gemini-1.5-flash-8b", "provider": ""},
    "moa": {"presets": {"default": {
        "reference_models": [{"provider": "gemini", "model": "gemini-2.5-pro-preview-05-06"}],
        "aggregator": {"provider": "openrouter", "model": "google/gemini-2.5-flash"}}}},
    "tts": {"provider": "gemini", "gemini": {"model": "gemini-2.5-flash-preview-tts"}},
    "other": {"nested": ["keep"]},
}


# ── The engine's config.yaml ────────────────────────────────────────────────


def test_every_place_of_a_qa33_gemini_profile_moves_to_gemini_3_8_flash(engine):
    _write(engine, QA33_GEMINI)
    (engine.home / ".env").write_text("GEMINI_API_KEY=\n", "utf-8")
    env_before = (engine.home / ".env").read_bytes()
    _run(engine)
    after = _read(engine)
    assert after["model"] == {"default": "gemini-3.8-flash", "provider": "gemini"}
    assert after["fallback_providers"] == [{"provider": "gemini", "model": "gemini-3.8-flash"},
                                           {"provider": "anthropic", "model": "claude-sonnet-5.5"}]
    assert after["fallback_model"] == {"provider": "google", "model": "gemini-3.8-flash"}
    assert after["delegation"]["model"] == "gemini-3.8-flash"  # inherits the main provider (gemini)
    assert after["delegation"]["fallback_providers"][0]["model"] == "gemini-3.8-flash"
    assert after["auxiliary"]["vision"] == {"provider": "auto", "model": "gemini-3.8-flash", "timeout": 120}
    assert after["auxiliary"]["compression"]["model"] == "gemini-3.8-flash"
    assert after["auxiliary"]["title_generation"] == {"provider": "auto", "model": ""}
    assert after["cron"]["model"] == "gemini-3.8-flash"
    preset = after["moa"]["presets"]["default"]
    assert preset["reference_models"][0]["model"] == "gemini-3.8-flash"
    assert preset["aggregator"] == {"provider": "openrouter", "model": "google/gemini-3.8-flash"}
    # Speech is not a chat model: its own Gemini TTS model stays.
    assert after["tts"] == QA33_GEMINI["tts"]
    assert after["other"] == {"nested": ["keep"]}
    assert (engine.home / ".env").read_bytes() == env_before
    record = json.loads(engine.ledger.read_text("utf-8"))[worker.RETIRED_LEDGER_KEY]
    assert record["model.default"] == {"from": "gemini-2.5-flash", "to": "gemini-3.8-flash", "provider": "gemini"}
    assert record["auxiliary.vision"]["from"] == "gemini/gemini-2.5-flash"
    assert record["moa.presets.default.aggregator"]["provider"] == "openrouter"
    assert len(record) == 10


def test_a_second_run_changes_nothing(engine):
    _write(engine, QA33_GEMINI)
    _run(engine)
    config, ledger, writes = engine.config.read_bytes(), engine.ledger.read_bytes(), engine.state["writes"]
    _run(engine)
    assert (engine.config.read_bytes(), engine.ledger.read_bytes(), engine.state["writes"]) == (config, ledger, writes)


@pytest.mark.parametrize("model", [
    "gemini-3.6-flash", "gemini-3.1-pro-preview", "gemini-4-neon", "gemini-2.5-flash-image",
    "gemini-2.5-flash-preview-tts", "gemini-2.0-flash-live-001", "gemini-2.5-flash-native-audio-preview",
    "gemini-2.5-computer-use-preview", "google/gemini-2.0-flash-exp:free", "gemini-25-flash", "",
])
def test_current_models_and_non_chat_models_stay(engine, model):
    data = {"model": {"default": model, "provider": "gemini"}}
    _write(engine, data)
    _run(engine)
    assert _read(engine) == data
    assert not engine.ledger.exists()


def test_a_router_without_a_verified_id_is_left_alone_and_reported(engine):
    data = {"model": {"default": "google/gemini-2.5-flash", "provider": "ai-gateway"},
            "fallback_providers": [{"provider": "kilocode", "model": "google/gemini-1.5-pro"},
                                   {"provider": "custom", "model": "gemini-2.5-flash"},
                                   {"provider": "openrouter", "model": "gemini-2.5-flash"}],
            "delegation": {"provider": "", "model": "gemini-2.5-pro"}}  # inherits ai-gateway: no bare 3.8 there
    _write(engine, data)
    _run(engine)
    assert _read(engine) == data
    report = worker.retired_models_report(engine.home)
    assert report["switched"] == []
    assert {row["place"]: row["provider"] for row in report["left"]} == {
        "model.default": "ai-gateway", "fallback_providers[0]": "kilocode", "fallback_providers[1]": "custom",
        "fallback_providers[2]": "openrouter", "delegation": "ai-gateway"}


def test_the_report_names_the_switches_and_the_replacements_by_id_form(engine):
    _write(engine, QA33_GEMINI)
    _run(engine)
    report = worker.retired_models_report(engine.home)
    assert {row["place"] for row in report["switched"]} >= {"model.default", "auxiliary.vision", "cron"}
    assert report["left"] == []
    assert report["replacements"]["gemini"] == {prefix: "gemini-3.8-flash"
                                                for prefix in ("", "models/", "gemini/", "google/")}
    assert report["replacements"]["google"] == report["replacements"]["gemini"]
    assert report["replacements"]["openrouter"] == {"google/": "google/gemini-3.8-flash"}
    assert report["replacements"]["vertex"] == {"google/": "google/gemini-3.8-flash"}
    assert "ai-gateway" not in report["replacements"] and "kilocode" not in report["replacements"]


def test_a_managed_config_or_key_is_never_written(engine):
    _write(engine, QA33_GEMINI)
    engine.state["managed"] = True
    _run(engine)
    assert _read(engine) == QA33_GEMINI
    engine.state["managed"] = False
    engine.managed.update({"model.default", "auxiliary.vision.model", "fallback_providers"})
    _run(engine)
    after = _read(engine)
    assert after["model"]["default"] == "gemini-2.5-flash"
    assert after["auxiliary"]["vision"]["model"] == "gemini/gemini-2.5-flash"
    assert after["fallback_providers"][0]["model"] == "gemini-2.0-flash"
    assert after["auxiliary"]["compression"]["model"] == "gemini-3.8-flash"
    assert after["delegation"]["model"] == "gemini-3.8-flash"


def test_an_edit_made_meanwhile_is_kept_and_the_next_run_switches(engine, monkeypatch):
    _write(engine, QA33_GEMINI)
    config_module = sys.modules["hermes_cli.config"]
    original = config_module.require_readable_config_before_write

    def read_then_edit(path, **kwargs):
        data = original(path)
        _write(engine, {**data, "display": {"skin": "person's edit"}})
        return data

    monkeypatch.setattr(config_module, "require_readable_config_before_write", read_then_edit)
    _run(engine)
    assert _read(engine)["display"] == {"skin": "person's edit"}
    assert _read(engine)["model"]["default"] == "gemini-2.5-flash"
    assert not engine.ledger.exists()
    monkeypatch.setattr(config_module, "require_readable_config_before_write", original)
    _run(engine)
    assert _read(engine)["model"]["default"] == "gemini-3.8-flash"
    assert _read(engine)["display"] == {"skin": "person's edit"}


def test_the_persons_later_choice_is_never_switched_again(engine):
    _write(engine, QA33_GEMINI)
    _run(engine)
    later = _read(engine)
    later["model"]["default"] = "gemini-2.5-pro"  # chosen by hand after the switch
    later["auxiliary"]["vision"]["model"] = "gemini-3.1-pro-preview"
    _write(engine, later)
    _run(engine)
    assert _read(engine) == later
    report = worker.retired_models_report(engine.home)
    assert [row["place"] for row in report["left"]] == ["model.default"]


def test_an_engine_without_the_catalog_switches_nothing(engine, monkeypatch):
    monkeypatch.delitem(sys.modules, "hermes_cli.models")
    monkeypatch.delitem(sys.modules, "hermes_cli.models_catalog_static")
    monkeypatch.delitem(sys.modules, "providers")
    monkeypatch.setattr(sys.modules["hermes_cli"], "models", None, raising=False)
    _write(engine, QA33_GEMINI)
    _run(engine)
    assert _read(engine) == QA33_GEMINI


def test_the_worker_answer_always_carries_the_report(engine, monkeypatch):
    _write(engine, QA33_GEMINI)
    _run(engine)
    monkeypatch.setattr(worker, "connectors_only", lambda wanted: {"ok": True, "connectors": "unchanged"})
    monkeypatch.setattr(sys, "argv", ["worker", "--hermes-root", str(engine.home), "--blocked", "delegation",
                                      "--connectors-only"])
    out = io.StringIO()
    with redirect_stdout(out):
        assert worker.main() == 0
    payload = json.loads(out.getvalue().strip().splitlines()[-1].removeprefix("IRIS_API_TOOLS="))
    assert payload["connectors"] == "unchanged"
    assert {row["place"] for row in payload["retired_models"]["switched"]} >= {"model.default"}

    def broken(wanted):
        raise RuntimeError("secret: value")

    monkeypatch.setattr(worker, "connectors_only", broken)
    out = io.StringIO()
    with redirect_stdout(out):
        assert worker.main() == 1
    payload = json.loads(out.getvalue().strip().splitlines()[-1].removeprefix("IRIS_API_TOOLS="))
    assert payload["ok"] is False and "secret" not in json.dumps(payload)
    assert payload["retired_models"]["switched"]


def _engine_root(tmp_path):
    root = tmp_path / "engine"
    (root / "hermes_cli").mkdir(parents=True)
    (root / "hermes_cli" / "models.py").write_text("# catalog\n", "utf-8")
    return root


def _counting_catalog(monkeypatch):
    calls = []

    def static_catalog(provider):
        calls.append(provider)
        return list(CATALOG.get(provider, []))

    monkeypatch.setattr(sys.modules["hermes_cli.models"], "static_catalog", static_catalog)
    return calls


def _new_process(monkeypatch):
    monkeypatch.setattr(worker, "_catalogs", {})
    monkeypatch.setattr(worker, "_provider_entries", {})


def test_the_engine_catalog_is_read_once_per_engine(engine, monkeypatch, tmp_path):
    root = _engine_root(tmp_path)
    monkeypatch.setattr(worker, "_engine_root", root)
    calls = _counting_catalog(monkeypatch)
    _write(engine, {"model": {"default": "claude-sonnet-5.5", "provider": "anthropic"},
                    "fallback_providers": [{"provider": "my-router", "model": "google/gemini-2.5-pro"}]})
    worker.prepare_provider_entries(engine.home)
    assert calls  # the first run reads the catalog (about 1.6 s in Hermes 1.0.0)…
    cached = json.loads(engine.ledger.read_text("utf-8"))[worker.RETIRED_CATALOG_KEY]
    assert cached["providers"]["gemini"] == {"canonical": "gemini", "": "gemini-3.8-flash", "google/": ""}
    assert cached["providers"]["openrouter"]["google/"] == "google/gemini-3.8-flash"
    assert cached["providers"]["my-router"] == {"canonical": "my-router", "": "", "google/": ""}
    ledger = engine.ledger.read_bytes()
    _new_process(monkeypatch)
    calls.clear()
    worker.prepare_provider_entries(engine.home)
    _run(engine)
    report = worker.retired_models_report(engine.home)
    assert calls == [] and engine.ledger.read_bytes() == ledger  # …the next ones never, and write nothing
    assert report["replacements"]["openrouter"] == {"google/": "google/gemini-3.8-flash"}
    assert [row["place"] for row in report["left"]] == ["fallback_providers[0]"]
    (root / "hermes_cli" / "models.py").write_text("# a new engine, a new catalog\n", "utf-8")
    _new_process(monkeypatch)
    worker.prepare_provider_entries(engine.home)
    assert calls  # a changed engine is asked again
    assert json.loads(engine.ledger.read_text("utf-8"))[worker.RETIRED_CATALOG_KEY]["engine"] != cached["engine"]


def test_a_damaged_cache_is_never_trusted(engine, monkeypatch, tmp_path):
    monkeypatch.setattr(worker, "_engine_root", _engine_root(tmp_path))
    worker.prepare_provider_entries(engine.home)
    data = json.loads(engine.ledger.read_text("utf-8"))
    data[worker.RETIRED_CATALOG_KEY]["providers"]["ai-gateway"] = {"canonical": "ai-gateway", "": "",
                                                                   "google/": "google/gemini-2.5-pro", "x": 1}
    engine.ledger.write_text(json.dumps(data), "utf-8")
    _new_process(monkeypatch)
    worker.prepare_provider_entries(engine.home)
    assert worker.gemini_replacement("ai-gateway", "google/gemini-2.5-flash") is None


def test_the_ledger_is_never_written_after_the_run_core_verifies(engine, monkeypatch, tmp_path):
    root = _engine_root(tmp_path)
    _write(engine, QA33_GEMINI)
    seen = {}

    def step(wanted):
        worker.keep_supported_gemini(engine.config, worker._profile_files(engine.home)[2])
        seen["ledger"] = engine.ledger.read_bytes()
        return {"ok": True, "connectors": "unchanged"}

    monkeypatch.setattr(worker, "connectors_only", step)
    monkeypatch.setattr(sys, "argv", ["worker", "--hermes-root", str(root), "--blocked", "delegation",
                                      "--connectors-only"])
    with redirect_stdout(io.StringIO()):
        assert worker.main() == 0
    assert worker.RETIRED_CATALOG_KEY in json.loads(seen["ledger"])
    assert engine.ledger.read_bytes() == seen["ledger"]  # the report only reads


def test_the_connectors_start_step_switches_too(engine, monkeypatch):
    _write(engine, QA33_GEMINI)
    monkeypatch.setattr(worker, "apply_connectors_policy", lambda *args: "unchanged")
    assert worker.connectors_only([]) == {"ok": True, "connectors": "unchanged"}
    assert _read(engine)["model"]["default"] == "gemini-3.8-flash"


# ── The id rule and the notice's words ──────────────────────────────────────


@pytest.mark.parametrize("model", [
    "gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-lite", "gemini-2.0-flash", "gemini-2.0-flash-001",
    "gemini-1.5-pro-002", "gemini-1.5-flash-8b", "models/gemini-2.5-flash", "gemini/gemini-2.5-pro",
    "google/gemini-2.5-flash", "Gemini-2.5-Flash", "gemini-3.8-flash", "gemini-2.5-flash-preview-tts",
    "gemini-2.0-flash-live-001", "google/gemini-2.0-flash-exp:free", "gpt-5.5", "", None, 25,
])
def test_core_and_the_worker_share_the_id_rule(model):
    assert retired_models.retired_gemini(model) == worker.retired_gemini(model)


@pytest.mark.parametrize(("model", "name"), [
    ("gemini-2.5-flash", "Gemini 2.5 Flash"), ("gemini-2.5-pro-preview-05-06", "Gemini 2.5 Pro"),
    ("google/gemini-2.0-flash-lite-001", "Gemini 2.0 Flash-Lite"), ("gemini-1.5-flash-8b", "Gemini 1.5 Flash-8B"),
    ("models/gemini-2.5-flash-lite-preview-06-17", "Gemini 2.5 Flash-Lite"),
])
def test_the_notice_names_the_real_old_model(model, name):
    assert retired_models.display_name(model) == name


def test_the_notice_words_are_the_owners_and_never_name_the_engine():
    assert retired_models.notice_text([{"from": "gemini-2.5-flash"}]) == ("Modelo de IA actualizado", OWNER_TEXT)
    title, text = retired_models.notice_text([{"from": "gemini-2.5-flash"}, {"from": "gemini-2.5-pro"}])
    assert text == ("Cambié tus modelos a Gemini 3.8 Flash porque Google retiró los anteriores "
                    "(Gemini 2.5 Flash y Gemini 2.5 Pro).")
    assert "hermes" not in (title + text).lower()


# ── IRIS' side: the report, the notice, the selector and the conversations ──


def _report(*switched, replacements=None, left=()):
    return {"switched": [{"place": place, "from": old, "to": new, "provider": "gemini"} for place, old, new in switched],
            "left": list(left),
            "replacements": replacements if replacements is not None else {
                "gemini": {"": "gemini-3.8-flash", "models/": "gemini-3.8-flash", "gemini/": "gemini-3.8-flash",
                           "google/": "gemini-3.8-flash"},
                "openrouter": {"google/": "google/gemini-3.8-flash"}}}


@pytest.fixture
def iris(monkeypatch, tmp_path):
    home = tmp_path / "iris"
    monkeypatch.setenv("IRIS_HOME", str(home))
    return home


def _notices():
    return SystemNoticeStore().inbox_rows()


def test_the_person_is_told_once_however_many_places_and_runs(iris):
    report = _report(("model.default", "gemini-2.5-flash", "gemini-3.8-flash"),
                     ("auxiliary.vision", "gemini/gemini-2.5-flash", "gemini-3.8-flash"),
                     ("fallback_providers[0]", "gemini-2.5-flash", "gemini-3.8-flash"))
    retired_models.apply_engine_report(report, None)
    retired_models.apply_engine_report(report, "default")  # the next turn's worker answers the same
    notices = _notices()
    assert len(notices) == 1
    assert (notices[0]["title"], notices[0]["text"]) == ("Modelo de IA actualizado", OWNER_TEXT)
    assert notices[0]["revision"] == 0 and notices[0]["inbox_status"] == "pending"


def test_news_joins_the_unread_notice_and_a_read_notice_is_never_repeated(iris):
    retired_models.apply_engine_report(_report(("model.default", "gemini-2.5-flash", "gemini-3.8-flash")))
    retired_models.apply_engine_report(_report(("model.default", "gemini-2.5-flash", "gemini-3.8-flash"),
                                               ("delegation", "gemini-2.5-pro", "gemini-3.8-flash")))
    [notice] = _notices()
    assert notice["revision"] == 1
    assert notice["text"].endswith("(Gemini 2.5 Flash y Gemini 2.5 Pro).")
    SystemNoticeStore().act(notice["id"], "read", expected_revision=1)
    # The same old model in another place later (a conversation, a fallback): no second notice.
    retired_models.tell([{"key": "conversation:default:s1:gemini-2.5-flash", "from": "gemini-2.5-flash"}])
    retired_models.apply_engine_report(_report(("cron", "gemini-2.5-pro", "gemini-3.8-flash")))
    assert len(_notices()) == 1
    # A model never named before is news: a new notice.
    retired_models.apply_engine_report(_report(("cron", "gemini-2.0-flash", "gemini-3.8-flash")))
    assert [row["text"] for row in _notices() if row["inbox_status"] == "pending"] == [
        "Cambié tu modelo a Gemini 3.8 Flash porque Google retiró el anterior (Gemini 2.0 Flash)."]


def test_an_empty_report_tells_nothing_and_left_places_are_only_logged(iris, caplog):
    caplog.set_level("INFO", logger="core.retired_models")
    retired_models.apply_engine_report(_report(left=[{"place": "model.default", "provider": "ai-gateway",
                                                      "model": "google/gemini-2.5-flash"}]))
    retired_models.apply_engine_report(None)
    retired_models.apply_engine_report({"switched": "nonsense", "replacements": []})
    assert _notices() == []
    assert "ai-gateway" in caplog.text


def test_the_selector_list_moves_once_and_keeps_the_persons_later_choice(iris):
    visible = ms.SelectorVisibilityStore()
    visible.save([{"provider": "gemini", "model": "gemini-2.5-flash"}, {"provider": "gemini", "model": "gemini-3.8-flash"},
                  {"provider": "openrouter", "model": "google/gemini-2.5-pro"},
                  {"provider": "ai-gateway", "model": "google/gemini-2.5-flash"},
                  {"provider": "anthropic", "model": "claude-sonnet-5.5"}])
    retired_models.apply_engine_report(_report())
    assert visible.load() == [{"provider": "gemini", "model": "gemini-3.8-flash"},
                              {"provider": "openrouter", "model": "google/gemini-3.8-flash"},
                              {"provider": "ai-gateway", "model": "google/gemini-2.5-flash"},
                              {"provider": "anthropic", "model": "claude-sonnet-5.5"}]
    assert len(_notices()) == 1
    chosen = [*visible.load(), {"provider": "gemini", "model": "gemini-2.5-flash"}]
    visible.save(chosen)  # added back by hand
    retired_models.apply_engine_report(_report())
    assert visible.load() == chosen


def test_no_list_means_every_model_and_stays_so(iris):
    retired_models.apply_engine_report(_report())
    assert ms.SelectorVisibilityStore().load() is None


def _service(iris):
    return ms.ModelSelectionService(ms.ConversationModelStore(iris / "conversation_models.json"),
                                    default_reader=lambda profile: {"provider": "gemini", "model": "gemini-3.8-flash"})


def test_a_conversation_locked_to_a_retired_model_moves_and_keeps_the_persons_later_choice(iris):
    retired_models.apply_engine_report(_report(("model.default", "gemini-2.5-flash", "gemini-3.8-flash")))
    service = _service(iris)
    service.store.set_selection(None, "s1", "gemini", "gemini-2.5-flash")
    plan = service.turn_plan(None, "s1")
    assert plan["fields"] == {"provider": "gemini", "model": "gemini-3.8-flash", "require_model_lock": True}
    assert ms.ConversationModelStore(iris / "conversation_models.json").selection(None, "s1") == {
        "provider": "gemini", "model": "gemini-3.8-flash"}
    assert len(_notices()) == 1  # Gemini 2.5 Flash was already told
    service.store.set_selection(None, "s1", "gemini", "gemini-2.5-flash")  # picked again by hand
    assert service.turn_plan(None, "s1")["model"] == "gemini-2.5-flash"


def test_a_conversation_on_its_own_retired_model_is_told_once(iris):
    retired_models.apply_engine_report(_report())
    service = _service(iris)
    service.store.set_selection("coder", "s9", "openrouter", "google/gemini-2.5-pro")
    assert service.turn_plan("coder", "s9")["model"] == "google/gemini-3.8-flash"
    assert service.turn_plan("coder", "s9")["model"] == "google/gemini-3.8-flash"
    [notice] = _notices()
    assert notice["text"].endswith("(Gemini 2.5 Pro).")


def test_a_conversation_on_an_unverified_router_or_without_a_record_is_unchanged(iris):
    service = _service(iris)
    service.store.set_selection(None, "s1", "gemini", "gemini-2.5-flash")
    assert service.turn_plan(None, "s1")["model"] == "gemini-2.5-flash"  # nothing verified yet
    retired_models.apply_engine_report(_report())
    service.store.set_selection(None, "s2", "ai-gateway", "google/gemini-2.5-flash")
    service.store.set_selection(None, "s3", "gemini", "gemini-3.1-pro-preview")
    assert service.turn_plan(None, "s2")["model"] == "google/gemini-2.5-flash"
    assert service.turn_plan(None, "s3")["model"] == "gemini-3.1-pro-preview"
    assert service.turn_plan(None, "s1")["model"] == "gemini-3.8-flash"


def test_a_rotated_conversation_keeps_the_record_of_its_switch(iris):
    retired_models.apply_engine_report(_report())
    service = _service(iris)
    service.store.set_selection(None, "old", "gemini", "gemini-2.5-flash")
    service.turn_plan(None, "old")
    service.store.set_selection(None, "old", "gemini", "gemini-2.5-flash")
    service.store.copy(None, "old", "new")
    assert service.turn_plan(None, "new")["model"] == "gemini-2.5-flash"


def test_ensure_steps_hand_the_report_to_core(iris, monkeypatch, tmp_path):
    report = _report(("model.default", "gemini-2.5-flash", "gemini-3.8-flash"))
    monkeypatch.setattr(hermes_api_tools, "_profile_home", lambda profile: tmp_path)
    monkeypatch.setattr(hermes_api_tools, "get_hermes_repo", lambda: tmp_path)
    monkeypatch.setattr(hermes_api_tools, "hermes_python_prefix", lambda: ["python"])
    monkeypatch.setattr(hermes_api_tools, "hermes_subprocess_env", lambda: {})
    monkeypatch.setattr(hermes_api_tools, "_permission_blocks", lambda home=None: ())
    monkeypatch.setattr(hermes_api_tools, "_run_worker",
                        lambda *args, **kwargs: (0, {"ok": True, "connectors": "unchanged", "retired_models": report}))
    assert hermes_api_tools.ensure_connectors_policy() == "unchanged"
    assert len(_notices()) == 1
    # A failed verification still tells what the engine switched (the turn is refused anyway).
    monkeypatch.setattr(hermes_api_tools, "_run_worker",
                        lambda *args, **kwargs: (1, {"ok": False, "retired_models": _report(
                            ("delegation", "gemini-2.0-flash", "gemini-3.8-flash"))}))
    assert hermes_api_tools.ensure_api_tools() is False
    assert len(_notices()) == 1 and _notices()[0]["text"].endswith("(Gemini 2.5 Flash y Gemini 2.0 Flash).")
    # A broken report never breaks the start.
    monkeypatch.setattr(hermes_api_tools, "_run_worker",
                        lambda *args, **kwargs: (0, {"ok": True, "connectors": "unchanged", "retired_models": report}))
    monkeypatch.setattr(retired_models, "apply_engine_report", lambda *args: 1 / 0)
    assert hermes_api_tools.ensure_connectors_policy() == "unchanged"


# ── The Bandeja: origin «system» ────────────────────────────────────────────


def _inbox():
    return InboxService(store=lambda: None, store_problem=lambda: "", system=SystemNoticeStore)


def test_the_notice_is_in_the_bandeja_with_read_and_dismiss(iris):
    retired_models.apply_engine_report(_report(("model.default", "gemini-2.5-flash", "gemini-3.8-flash")))
    snapshot = _inbox().snapshot()
    [item] = [row for row in snapshot["items"] if row["origin"] == "system"]
    assert snapshot["sources"]["system"] == {"status": "ok", "message": ""}
    assert snapshot["unread"] == 1
    assert (item["title"], item["text"], item["outcome"]) == ("Modelo de IA actualizado", OWNER_TEXT, "notice")
    assert item["actions"] == ["read", "dismiss"] and item["key"] == f"system:default:{item['source_id']}"
    answer = _inbox().act(item["key"], "read", expected_revision=0)
    assert answer["changed"] and answer["unread"] == 0 and answer["item"]["actions"] == ["unread", "dismiss"]
    assert _inbox().act(item["key"], "read", expected_revision=1)["changed"] is False
    with pytest.raises(HTTPException) as conflict:
        _inbox().act(item["key"], "dismiss", expected_revision=0)
    assert conflict.value.status_code == 409
    dismissed = _inbox().act(item["key"], "dismiss", expected_revision=1)["item"]
    assert dismissed["delivery"]["status"] == "dismissed" and dismissed["actions"] == ["restore"]
    assert _inbox().act(item["key"], "restore", expected_revision=2)["unread"] == 1
    with pytest.raises(HTTPException) as unknown:
        _inbox().act("system:default:" + "0" * 32, "read", expected_revision=0)
    assert unknown.value.status_code == 404


def test_an_unreadable_notice_file_is_said_never_shown_as_empty(iris):
    iris.mkdir(parents=True, exist_ok=True)
    (iris / "system_notices.json").write_text("{not json", "utf-8")
    snapshot = _inbox().snapshot()
    assert snapshot["sources"]["system"]["status"] == "unavailable"
    assert "IRIS" in snapshot["sources"]["system"]["message"]


def test_a_system_item_is_a_notice_of_iris_never_an_app_or_a_rule():
    base = {"schema": "iris.inbox-item/v1", "key": "system:default:" + "a" * 32, "origin": "system",
            "profile": "default", "source_id": "a" * 32, "title": "Modelo", "created_at": 1.0, "updated_at": 1.0}
    assert InboxItem.model_validate({**base, "outcome": "notice"}).origin == "system"
    for extra in ({"outcome": "completed"}, {"outcome": "notice", "rule_id": "b" * 32},
                  {"outcome": "notice", "app_id": "chess", "app_name": "Chess"}):
        with pytest.raises(ValueError):
            InboxItem.model_validate({**base, **extra})


def test_a_listener_hears_a_new_notice_once(iris):
    calls = []
    from core import system_notices

    def heard():
        calls.append(1)

    system_notices.add_listener(heard)
    try:
        retired_models.apply_engine_report(_report(("model.default", "gemini-2.5-flash", "gemini-3.8-flash")))
        retired_models.apply_engine_report(_report(("model.default", "gemini-2.5-flash", "gemini-3.8-flash")))
    finally:
        system_notices.remove_listener(heard)
    assert calls == [1]
