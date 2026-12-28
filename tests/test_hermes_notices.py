"""Hermes turn notices are never Iris's voice (core/hermes_notices.py, 2026-12-04).

The notice texts are Hermes 0.23.3's own (agent/turn_explainers.py and the
``explainer`` catalog in locales/*.yaml); the first one is the reply a local
qwen3.5-9b turn produced in artifacts/modelo-local-claude-20261204/resultado-9b.json.
"""

from __future__ import annotations

import json

import pytest

from core import hermes_notices
from core.hermes_bridge import HermesBridge
from core.config import IRISConfig
from core.hermes_notices import (
    NO_REPLY_PREFIXES, find_notice, is_interrupted_text, notice_reply,
)

SEEN_2026_12_04 = (
    "⚠️ No reply: qwen3.5-9b didn't produce a reply this time, even after retries. "
    "Send `continue` to try again, or switch models with /model."
)
CLI_HINTS = ("/model", "/retry", "/new", "`", "continue", "Hermes", "hermes", "max_iterations")


def _assert_iris_words(text: str) -> None:
    assert text and not any(hint in text for hint in CLI_HINTS), text


def test_the_reply_seen_on_2026_12_04_becomes_a_spanish_line():
    notice = find_notice(SEEN_2026_12_04)
    assert notice is not None
    assert notice.kind == "empty_response_exhausted"
    assert notice.raw == SEEN_2026_12_04 and notice.leading == ""
    assert notice.spoken.startswith("No me salió la respuesta esta vez.")
    assert notice.retryable is True
    reply = notice_reply(notice)
    assert reply["texto_hablado"] == notice.spoken
    assert reply["emocion"] == "pensativa" and reply["animacion_virtual"] == "pensar"
    assert reply["_provider_error"] == {
        "kind": "no_reply", "reason": "empty_response_exhausted", "retryable": True,
        "raw": SEEN_2026_12_04,
    }


@pytest.mark.parametrize("kind", sorted(hermes_notices._EN_BODIES))
def test_every_english_explainer_is_named_by_its_text(kind):
    body = hermes_notices._EN_BODIES[kind].format(model="gemma-3 (local)")
    notice = find_notice("⚠️ No reply: " + body)
    assert notice is not None and notice.kind == kind
    _assert_iris_words(notice.spoken)
    _assert_iris_words(notice.error)


@pytest.mark.parametrize("prefix", NO_REPLY_PREFIXES)
def test_the_marker_is_recognised_in_every_hermes_locale(prefix):
    notice = find_notice(prefix + "texto del catálogo traducido de Hermes.")
    assert notice is not None
    assert notice.kind == "no_reply"
    _assert_iris_words(notice.spoken)


def test_the_stream_exit_reason_names_the_cause_before_the_text():
    spanish = "⚠️ Sin respuesta: se alcanzó el límite máximo de iteraciones de herramientas."
    notice = find_notice(spanish, exit_reason="max_iterations_reached(25/25)")
    assert notice is not None and notice.kind == "max_iterations_reached"
    assert "dime que siga" in notice.spoken
    persistence = find_notice(
        "⚠️ No reply: Hermes couldn't save this conversation to disk, so it stopped.",
        exit_reason="session_persistence_failed",
    )
    assert persistence is not None and persistence.kind == "session_persistence_failed"
    _assert_iris_words(persistence.spoken)


def test_an_unknown_exit_reason_falls_back_to_the_text():
    notice = find_notice(SEEN_2026_12_04, exit_reason="something_new_in_hermes")
    assert notice is not None and notice.kind == "empty_response_exhausted"


def test_hermes_fixed_texts_without_the_marker():
    empty = find_notice("(empty)")
    assert empty is not None and empty.kind == "empty_response_exhausted"
    pending = find_notice(
        "No reply: the turn stopped while a tool result was still pending. "
        "Send `continue` to let the model summarize."
    )
    assert pending is not None and pending.kind == "pending_tool_result"
    refused = find_notice(
        "⚠️ OpenRouter's safety filter refused this request, so the model didn't answer. "
        "That message has been left out of this conversation, so you're not stuck — just ask "
        "something else and you can keep going. Rewording it, removing any sensitive attachments, "
        "or switching models with /model can also help.\n\nProvider said: blocked"
    )
    assert refused is not None and refused.kind == "content_policy_blocked"
    assert refused.retryable is False
    _assert_iris_words(refused.spoken)


def test_a_notice_appended_to_a_partial_reply_keeps_the_partial_apart():
    text = (
        "Hola, me lla\n\n⚠️ No reply: streaming stopped early and only a partial response was "
        "recovered. Send `continue` to resume from where it stopped."
    )
    notice = find_notice(text)
    assert notice is not None and notice.kind == "partial_stream_recovery"
    assert notice.leading == "Hola, me lla"
    assert notice.raw.startswith("⚠️ No reply: streaming stopped early")


@pytest.mark.parametrize("text", [
    "",
    "   ",
    json.dumps({"texto_hablado": "⚠️ No reply: así se ve el aviso del motor.", "emocion": "neutral"},
               ensure_ascii=False),
    "El aviso dice ⚠️ No reply: y luego algo más.",
    "No reply: is what the CLI prints.",
    "(empty) no es una respuesta vacía",
    "Hola, soy Iris.",
])
def test_real_answers_are_not_notices(text):
    assert find_notice(text) is None


def test_interrupted_texts():
    assert is_interrupted_text("Operation interrupted: waiting for model response (1.5s elapsed).")
    assert is_interrupted_text("Operation interrupted during retry (rate limit, attempt 2/3).")
    assert is_interrupted_text("Operation interrupted.")
    assert not is_interrupted_text("Operation interrupted by the user is a phrase")
    assert not is_interrupted_text('{"texto_hablado": "Operation interrupted: no."}')


@pytest.mark.parametrize("kind", sorted(hermes_notices._COPY))
def test_every_iris_line_is_plain_spanish(kind):
    spoken, error, _retryable = hermes_notices._COPY[kind]
    _assert_iris_words(spoken)
    _assert_iris_words(error)
    assert error[:1].islower(), "the panel prints it after «no respondió:»"


def test_the_legacy_parser_replaces_the_notice(caplog):
    bridge = HermesBridge(IRISConfig())
    with caplog.at_level("WARNING", logger="IRIS.hermes_bridge"):
        reply = bridge._parse_iris_response(SEEN_2026_12_04)
    assert reply["texto_hablado"].startswith("No me salió la respuesta")
    assert reply["_provider_error"]["raw"] == SEEN_2026_12_04
    assert SEEN_2026_12_04 in caplog.text
    sentinel = bridge._parse_iris_response("(empty)")
    assert sentinel["texto_hablado"].startswith("No me salió la respuesta")


def test_the_legacy_parser_keeps_a_complete_reply_before_the_notice():
    answer = {"texto_hablado": "Listo, lo apunté.", "emocion": "feliz", "animacion_virtual": "nod"}
    text = json.dumps(answer, ensure_ascii=False) + (
        "\n\n⚠️ No reply: streaming stopped early and only a partial response was recovered. "
        "Send `continue` to resume from where it stopped."
    )
    assert HermesBridge(IRISConfig())._parse_iris_response(text) == answer


# ── Hermes 1.0: a provider that moved out of core into a plugin (2026-12-09) ──
# The texts are Hermes 1.0.0's own (hermes_cli/left_core_migration/hints.py and migrate.py); the
# first is what a «Google (Gemini)» profile got from 1.0.0 without the plugin (evaluation 2026-12-08).

GEMINI_MISSING = (
    "Unknown provider 'gemini'.\n\nGoogle (Gemini & Google AI Ultra) moved out of core into the 'google' "
    "plugin: install it with `hermes plugins install google`."
)
GEMINI_FAILED = (
    "Unknown provider 'gemini'.\n\nGoogle (Gemini & Google AI Ultra) moved out of core into the 'google' "
    "plugin, which is installed but failed to load (ImportError: x): run `hermes plugins update google`, "
    "or see `hermes logs` for the cause."
)
COPILOT_OFF = (
    "⚠ GitHub Copilot moved out of core and its 'github-copilot' plugin is not installed, so it is off. "
    "security.allow_lazy_installs is off, so Hermes did not fetch it: run `hermes plugins install github-copilot`."
)


@pytest.mark.parametrize("text", [GEMINI_MISSING, GEMINI_FAILED])
def test_gemini_is_bundled_so_its_left_core_text_means_it_did_not_load(text):
    notice = hermes_notices.left_core_provider_notice(text)
    assert notice.kind == "provider_left_core" and notice.retryable is False
    assert notice.spoken.startswith("No pude cargar Google (Gemini) en el motor de IA.")
    assert "Configuración" in notice.spoken and "«Inteligencia artificial»" in notice.spoken
    assert notice.raw == text.strip()
    for shown in (notice.spoken, notice.error):
        _assert_iris_words(shown)
        assert "plugin" not in shown and "Ultra" not in shown
    assert notice.error[:1].islower() or notice.error.startswith("Google")


def test_a_provider_this_build_lacks_is_named_in_spanish():
    notice = hermes_notices.left_core_provider_notice(COPILOT_OFF)
    assert notice.spoken == ("GitHub Copilot ya no viene dentro del motor de IA y esta versión de IRIS no lo "
                             "incluye. Elige otro proveedor en Configuración, paso «Inteligencia artificial».")
    _assert_iris_words(notice.error)
    other = hermes_notices.left_core_provider_notice(
        "Unknown provider 'acme'.\n\nAcme Cloud moved out of core into the 'acme' plugin: install it with "
        "`hermes plugins install acme`.")
    assert other.spoken.startswith("Acme Cloud ya no viene dentro del motor de IA")


@pytest.mark.parametrize("text", [
    "", "Hola, ¿qué tal?", SEEN_2026_12_04,
    "The 'google' plugin is great", "Unknown provider 'nadie'.",
    '{"texto_hablado": "Google moved out of core into the town"}',
])
def test_other_texts_are_not_left_core_notices(text):
    assert hermes_notices.left_core_provider_notice(text) is None


def test_the_legacy_parser_says_the_left_core_notice_in_spanish(caplog):
    bridge = HermesBridge(IRISConfig())
    with caplog.at_level("WARNING", logger="IRIS.hermes_bridge"):
        reply = bridge._parse_iris_response(GEMINI_MISSING)
    assert reply["texto_hablado"].startswith("No pude cargar Google (Gemini)")
    assert reply["_provider_error"]["reason"] == "provider_left_core"
    assert "hermes plugins install google" in caplog.text, "the original stays in the log"
    # A model's own answer that merely quotes the sentence is never replaced.
    quoted = 'Me dijeron: "Google moved out of core into the \'google\' plugin". ¿Qué significa?'
    assert "No pude cargar" not in json.dumps(bridge._parse_iris_response(quoted), ensure_ascii=False)
