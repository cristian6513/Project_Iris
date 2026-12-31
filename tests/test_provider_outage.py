"""Without internet, or with the provider down, the person knows it in about a minute and in plain words."""

from __future__ import annotations

import pytest
import yaml

from core.hermes_bridge import HermesBridge
from core.hermes_notices import provider_failure_notice
from wizard import hermes_config

_TAIL = (" — it looks temporarily unavailable. Wait a minute and send /retry, or switch models with /model. To avoid this "
         "in future, add a backup provider with `hermes fallback add`.\n\nProvider said: {}")
# Hermes 1.0.0's own texts (agent/turn_failure_copy.py and conversation_loop._billing_terminal_label).
TEXTS = {
    "custom didn't respond in time on any of 3 attempts" + _TAIL.format("Connection error."): ("provider_unreachable", "internet"),
    "OpenRouter didn't answer after 3 attempts" + _TAIL.format("x"): ("provider_unreachable", "internet"),
    "custom returned a server error on all 3 attempts" + _TAIL.format("HTTP 500"): ("provider_down", "minutos"),
    "Google (Gemini) reported it was overloaded on all 3 attempts" + _TAIL.format("HTTP 529"): ("provider_down", "minutos"),
    "custom rate-limited every one of 3 attempts" + _TAIL.format("HTTP 429"): ("provider_rate_limited", "límite"),
    # OpenRouter's own words after three attempts (the owner's clean Windows, 2026-12-31).
    "OpenRouter rate-limited every one of 3 attempts" + _TAIL.format("HTTP 429: Provider returned error"):
        ("provider_model_busy", "lleno"),
    "OpenRouter rate-limited every one of 3 attempts" + _TAIL.format(
        "HTTP 429: Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day"):
        ("provider_free_day_limit", "cada día"),
    "OpenRouter rate-limited every one of 3 attempts" + _TAIL.format("HTTP 429: Rate limit exceeded: free-models-per-min. "):
        ("provider_free_minute_limit", "minuto"),
    "Nous Portal is rate-limiting requests right now — its usage limit resets in 5h. Send /retry after that, or switch "
    "models with /model. To avoid this in future, add a backup provider with `hermes fallback add`.\n\n"
    "Provider said: HTTP 429": ("provider_rate_limited", "límite"),
    "custom rejected your API key, so the model can't be reached. Update it in Settings → Providers, or run "
    "`hermes setup` in a terminal.": ("provider_auth", "Configuración"),
    "Billing or credits exhausted: HTTP 402: Payment Required": ("provider_credit", "saldo"),
}


@pytest.mark.parametrize("text, expected", TEXTS.items(), ids=[kind for kind, _ in TEXTS.values()])
def test_each_failure_says_what_happened_and_what_to_do(text, expected):
    kind, word = expected
    notice = provider_failure_notice(text)
    assert notice is not None and notice.kind == kind and word in notice.spoken
    for shown in (notice.spoken, notice.error):
        assert "Hermes" not in shown and "/" not in shown and "`" not in shown


@pytest.mark.parametrize("text", ["", "Claro: el servidor didn't respond in time, eso significa que tardó.",
                                  "No pude completar la respuesta.", "Unknown provider 'copilot'.",
                                  # IRIS already answers this one, with the model's name and the panel.
                                  "Model 'x/y' isn't available on custom. Pick a different model with /model."])
def test_any_other_text_is_left_alone(text):
    assert provider_failure_notice(text) is None


def test_a_busy_free_model_never_blames_the_person_and_a_spent_day_is_not_retried():
    busy, day, unknown = (provider_failure_notice("OpenRouter rate-limited every one of 3 attempts — " + words) for words in (
        "Provider said: HTTP 429: Provider returned error", "Provider said: HTTP 429: free-models-per-day", "HTTP 429"))
    assert "límite" not in busy.spoken + busy.error and busy.retryable
    assert not day.retryable and "otro proveedor" in day.spoken  # every free model shares that limit
    assert "puede que" in unknown.spoken and unknown.retryable
    # The words alone are not a failure: a model's answer that quotes them is left alone.
    assert provider_failure_notice("El registro dice «Provider returned error» y free-models-per-day.") is None


@pytest.mark.parametrize("body, word", [
    ("Error code: 429 - {'error': {'message': 'Provider returned error', 'code': 429}}", "lleno"),
    ("Error code: 429 - {'error': {'message': 'Rate limit exceeded: free-models-per-day'}}", "cada día"),
    ("Error code: 429 - {'error': {'message': 'slow down'}}", "Espera un momento"),
])
def test_the_older_wrapped_error_says_the_same(body, word):
    assert word in HermesBridge._parse_provider_error(object.__new__(HermesBridge), body)["texto_hablado"]


def _config(tmp_path, monkeypatch, text):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    path = tmp_path / "config.yaml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    assert hermes_config.get_config_yaml_path() == path  # never the real profile
    return path


@pytest.mark.real_outage_wait_default
@pytest.mark.parametrize("text, result, cycles", [
    ("model:\n  default: m\n", "written", 1),
    ("agent:\n  disabled_toolsets:\n    - connections\n", "written", 1),
    ("agent:\n  auto_recovery_cycles: 5\n", "kept", 5),
    ("agent:\n  auto_recovery_cycles: 0\n", "kept", 0),
])
def test_a_profile_that_never_chose_waits_once(tmp_path, monkeypatch, text, result, cycles):
    path = _config(tmp_path, monkeypatch, text)
    before = yaml.safe_load(text)
    assert hermes_config.ensure_outage_wait_default() == result
    after = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert after["agent"].pop("auto_recovery_cycles") == cycles
    before.setdefault("agent", {}).pop("auto_recovery_cycles", None)
    assert after == before  # nothing else changed


@pytest.mark.real_outage_wait_default
@pytest.mark.parametrize("text, result", [(None, "absent"), ("model: [roto\n", "skipped"), ("agent: hola\n", "skipped"), ("- 1\n", "skipped")])
def test_a_missing_or_unexpected_config_is_not_touched(tmp_path, monkeypatch, text, result):
    path = _config(tmp_path, monkeypatch, text)
    assert hermes_config.ensure_outage_wait_default() == result
    assert (path.read_text(encoding="utf-8") if text is not None else path.exists()) == (text if text is not None else False)


def test_the_bridge_uses_the_words(monkeypatch):
    source = __import__("inspect").getsource(HermesBridge)
    assert "provider_failure_notice(error)" in source and "provider_failure_notice(content)" in source
