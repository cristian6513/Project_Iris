"""Hermes turn notices that must never become Iris's voice (2026-12-04).

When a turn ends without a usable answer, Hermes writes a notice for its own
CLI/TUI in place of the reply (``agent/turn_explainers.py`` and the
``explainer.*`` catalog in ``locales/*.yaml``, Hermes 0.23.3), for example::

    ⚠️ No reply: qwen3.5-9b didn't produce a reply this time, even after
    retries. Send `continue` to try again, or switch models with /model.

The session stream carries it as the turn's ``assistant.completed`` content.
For the empty-reply case the run even ends ``completed`` (Hermes counts it
as advisory) and without ``turn_exit_reason``, so the text is the only
signal. When the run does carry ``turn_exit_reason`` (failed turns), that
names the cause; the text still decides whether the content is a notice.

Matching is exact: the no-reply marker Hermes puts in front of every such
notice (one per locale, copied verbatim), Hermes' empty-terminal sentinel
``(empty)``, its fixed fallback for a pending tool result, and the fixed lead
of its safety-filter refusal. A notice keeps its original text for the logs;
Iris says a short Spanish line instead, without CLI hints.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# ``explainer.no_reply_prefix`` in every locale Hermes 0.23.3 ships. Hermes
# speaks English unless ``display.language``/``HERMES_LANGUAGE`` is set; IRIS
# sets neither, but a person may have.
NO_REPLY_PREFIXES: tuple[str, ...] = (
    "⚠️ No reply: ",                 # en
    "⚠️ Sin respuesta: ",            # es
    "⚠️ Geen antwoord: ",            # af
    "⚠️ لا رد: ",                    # ar
    "⚠️ Keine Antwort: ",            # de
    "⚠️ Pas de réponse : ",          # fr
    "⚠️ Gan freagra: ",              # ga
    "⚠️ Nincs válasz: ",             # hu
    "⚠️ Nessuna risposta: ",         # it
    "⚠️ 応答なし: ",                  # ja
    "⚠️ 응답 없음: ",                 # ko
    "⚠️ Sem resposta: ",             # pt
    "⚠️ Нет ответа: ",               # ru
    "⚠️ Yanıt yok: ",                # tr
    "⚠️ Немає відповіді: ",          # uk
    "⚠️ 沒有回覆： ",                 # zh-hant
    "⚠️ 无回复：",                    # zh (no trailing space in Hermes' catalog)
)

# Hermes' delivery text when retries ran out and its explainer is switched off
# (``display.turn_completion_explainer: false``): ``_terminal_empty``.
EMPTY_SENTINEL = "(empty)"

# ``turn_finalizer.finalize_turn``: the pending-tool close when the explainer is off.
_PENDING_TOOL_FALLBACK = (
    "No reply: the turn stopped while a tool result was still pending. "
    "Send `continue` to let the model summarize."
)

# ``turn_failure_copy.content_policy_copy`` behind "⚠️ " (``turn_recovery`` and
# ``turn_truncation``): the provider label varies, the lead does not.
_CONTENT_POLICY = re.compile(
    r"⚠️ .{1,120}?'s safety filter refused this request, so the model didn't answer\. ",
    re.DOTALL,
)

# English bodies after the marker (``locales/en.yaml`` → ``explainer``), used to
# name the cause when the stream carries no ``turn_exit_reason``.
_EN_BODIES: dict[str, str] = {
    "empty_response_exhausted": (
        "{model} didn't produce a reply this time, even after retries. "
        "Send `continue` to try again, or switch models with /model."
    ),
    "all_retries_exhausted_no_response": (
        "the model provider didn't answer after all retries. Send /retry, or switch models with /model."
    ),
    "partial_stream_recovery": (
        "streaming stopped early and only a partial response was recovered. "
        "Send `continue` to resume from where it stopped."
    ),
    "fallback_prior_turn_content": (
        "no new content was produced this turn; showing recovered prior context. Send `continue` to retry."
    ),
    "redirect_restart_limit_exceeded": (
        "the request was cancelled by a new correction on every attempt, so the turn stopped instead of "
        "retrying forever. Your last correction is queued as the next message."
    ),
    "rebuilt_restart_limit_exceeded": (
        "every provider in the fallback chain kept failing over, so the turn stopped instead of retrying "
        "forever. Send `continue` or switch provider."
    ),
    "budget_exhausted": (
        "the per-turn iteration/cost budget was exhausted before a final answer. Send `continue` to keep going."
    ),
    "ollama_runtime_context_too_small": (
        "the local model's context window was too small to finish. "
        "Increase the context size or use a larger model."
    ),
    "pending_tool_result": (
        "the turn stopped while a tool result was still pending and the model produced no follow-up text. "
        "Send `continue` to let it summarize."
    ),
    "interrupted_during_api_call": (
        "the request was interrupted mid-call before a reply was received. Send `continue` to retry."
    ),
    "max_iterations_reached": (
        "the maximum tool-iteration limit was reached before a final answer. "
        "Send `continue` to keep going, or raise `max_iterations`."
    ),
    "error_near_max_iterations": (
        "an error occurred near the iteration limit before a final answer. "
        "Check the tool output above, then send `continue`."
    ),
    "repeated_outer_errors": (
        "the turn kept failing with repeated errors and was stopped early instead of retrying forever. "
        "Check the errors above, then send `continue` to retry."
    ),
}
_EN_PATTERNS = {
    kind: re.compile(re.escape(body).replace(re.escape("{model}"), ".{1,200}?") + r"\Z", re.DOTALL)
    for kind, body in _EN_BODIES.items()
}

# What Iris says (spoken), the clause the chat notice and the model selector show
# after «El modelo X no respondió:», and whether sending again may help.
_GENERIC = (
    "No me salió la respuesta esta vez. ¿Me lo repites o probamos con otro modelo?",
    "no devolvió ninguna respuesta",
    True,
)
_COPY: dict[str, tuple[str, str, bool]] = {
    "empty_response_exhausted": (
        _GENERIC[0], "no devolvió ningún texto, ni después de varios intentos", True,
    ),
    "empty_reply": (_GENERIC[0], "no devolvió ningún texto", True),
    "all_retries_exhausted_no_response": (
        "El modelo no me contestó, ni después de varios intentos. Prueba otra vez en un momento o elige otro modelo.",
        "no contestó, ni después de varios intentos", True,
    ),
    "partial_stream_recovery": (
        "Se me cortó la respuesta a mitad. ¿Me lo repites?",
        "la respuesta se cortó a mitad", True,
    ),
    "fallback_prior_turn_content": (
        "No me salió nada nuevo esta vez. ¿Me lo repites?",
        "no dio una respuesta nueva", True,
    ),
    "interrupted_during_api_call": (
        "Se cortó la conexión con el modelo antes de que respondiera. ¿Me lo repites?",
        "se interrumpió antes de responder", True,
    ),
    "redirect_restart_limit_exceeded": (
        "Paré esta respuesta porque llegaron cambios mientras la preparaba. Dime otra vez qué necesitas.",
        "se detuvo porque llegaron cambios seguidos", True,
    ),
    "rebuilt_restart_limit_exceeded": (
        "Ningún modelo de respaldo pudo responder, así que paré. Prueba otra vez o elige otro modelo.",
        "ningún modelo de respaldo pudo responder", True,
    ),
    "budget_exhausted": (
        "Me quedé a medias: se acabaron los pasos para este mensaje. Si quieres, dime que siga y continúo.",
        "se acabaron los pasos antes de terminar", True,
    ),
    "pending_tool_result": (
        "Me quedé a medias después de usar una herramienta. Si quieres, dime que siga y continúo.",
        "se detuvo después de usar una herramienta", True,
    ),
    "error_near_max_iterations": (
        "Tuve un error justo antes de terminar. Si quieres, dime que siga y lo intento otra vez.",
        "tuvo un error antes de terminar", True,
    ),
    "repeated_outer_errors": (
        "Tuve varios errores seguidos y paré para no insistir. ¿Lo intentamos otra vez?",
        "se detuvo tras varios errores seguidos", True,
    ),
    "ollama_runtime_context_too_small": (
        "Al modelo local no le alcanzó el contexto para terminar. "
        "Prueba con más contexto o con un modelo más grande.",
        "el contexto del modelo local se quedó corto", False,
    ),
    "session_persistence_failed": (
        "No pude guardar esta conversación, así que paré para no perder nada. "
        "Envíame el mensaje otra vez en un momento.",
        "no se pudo guardar la conversación", True,
    ),
    "content_policy_blocked": (
        "El filtro de seguridad del proveedor rechazó ese mensaje, así que el modelo no respondió. "
        "Lo dejé fuera de la conversación: puedes preguntarme otra cosa.",
        "el filtro de seguridad del proveedor rechazó el mensaje", False,
    ),
}
_COPY["max_iterations_reached"] = _COPY["budget_exhausted"]

# ``turn_exit_reason`` values that carry a detail: ``max_iterations_reached(3/3)``,
# ``interrupted_during_api_call(<issuer>)``, ``session_persistence_failed`` + cause.
_EXIT_PREFIXES = ("max_iterations_reached", "interrupted_during_api_call", "session_persistence_failed")

# ``conversation_loop.INTERRUPT_WAITING_FOR_MODEL_PREFIX`` and its siblings: the
# text of a turn Hermes interrupted. Hermes' own gateway drops it as noise.
_INTERRUPTED = re.compile(r"Operation interrupted(?:[:.]| during )")

NOTICE_EMOTION = "pensativa"
NOTICE_ANIMATION = "pensar"


@dataclass(frozen=True)
class HermesNotice:
    """A Hermes notice found in a turn's reply text."""

    kind: str       # Hermes' cause (its ``turn_exit_reason`` family), or "no_reply"
    raw: str        # the notice as Hermes wrote it: logs and diagnostics only
    leading: str    # text before an appended notice (a partial reply), else ""
    spoken: str     # what Iris says instead
    error: str      # clause for the turn outcome («El modelo X no respondió: …»)
    retryable: bool


def _kind_from_exit_reason(exit_reason: str) -> str:
    reason = (exit_reason or "").strip()
    if reason in _COPY:
        return reason
    for prefix in _EXIT_PREFIXES:
        if reason.startswith(prefix):
            return prefix
    return ""


def _kind_from_body(body: str) -> str:
    return next((kind for kind, pattern in _EN_PATTERNS.items() if pattern.match(body)), "")


def _split_marked(text: str) -> tuple[str, str, str] | None:
    """``(leading, notice, body)`` when ``text`` is, or ends with, a marked notice.

    Hermes replaces an empty reply with the notice, or appends it to a partial
    one after a blank line; it is always the last thing in the text.
    """
    for prefix in NO_REPLY_PREFIXES:
        if text.startswith(prefix):
            return "", text, text[len(prefix):]
    best: tuple[int, str] | None = None
    for prefix in NO_REPLY_PREFIXES:
        at = text.rfind("\n\n" + prefix)
        if at >= 0 and (best is None or at > best[0]):
            best = (at, prefix)
    if best is None:
        return None
    at, prefix = best
    notice = text[at + 2:]
    return text[:at].strip(), notice, notice[len(prefix):]


def _notice(kind: str, raw: str, leading: str = "") -> HermesNotice:
    spoken, error, retryable = _COPY.get(kind, _GENERIC)
    return HermesNotice(kind=kind or "no_reply", raw=raw, leading=leading,
                        spoken=spoken, error=error, retryable=retryable)


def find_notice(content: str, *, exit_reason: str = "") -> HermesNotice | None:
    """The Hermes notice in a turn's reply text, or None for a real answer.

    ``exit_reason`` is the stream's ``turn_exit_reason`` when it carries one:
    it names the cause; the text alone decides whether there is a notice.
    """
    text = (content or "").strip()
    if not text:
        return None
    structured = _kind_from_exit_reason(exit_reason)
    if text == EMPTY_SENTINEL:
        return _notice(structured or "empty_response_exhausted", text)
    if text == _PENDING_TOOL_FALLBACK:
        return _notice(structured or "pending_tool_result", text)
    if _CONTENT_POLICY.match(text):
        return _notice("content_policy_blocked", text)
    marked = _split_marked(text)
    if marked is None:
        return None
    leading, raw, body = marked
    return _notice(structured or _kind_from_body(body.strip()), raw, leading)


def empty_reply_notice() -> HermesNotice:
    """A completed run with no text at all: the model said nothing.

    Hermes 0.23.3 stores a session-API turn's user row as an
    ``internal_notification``; when the model then answers empty without
    calling a tool, Hermes ends the turn quietly (``notification_no_reply``:
    no retries, no notice, an empty reply on a completed run). Checked with
    the packaged Hermes against a model that only reasons (2026-12-04).
    """
    return _notice("empty_reply", "")


# Hermes 1.0 words a provider failure for its own chat (``agent/turn_failure_copy.py``): English, with
# terminal commands. IRIS said «No pude completar la respuesta» for all of them, so a person without
# internet, with a wrong key or without credit could not tell what to do (2026-12-22).
_PROVIDER_FAILURES: tuple[tuple[str, re.Pattern[str], tuple[str, str, bool]], ...] = (
    ("provider_unreachable", re.compile(r".{1,120}? didn't (?:respond in time on any of|answer after) \d+ attempts"), (
        "No pude comunicarme con tu servicio de IA. Revisa tu conexión a internet o, si tu IA funciona en este "
        "equipo, que esté abierta. Después escríbeme otra vez.",
        "no hubo respuesta del servicio; revisa tu conexión a internet", True)),
    ("provider_down", re.compile(
        r".{1,120}? (?:returned a server error|reported it was overloaded) on all \d+ attempts"), (
        "Tu servicio de IA está fallando ahora mismo; no es culpa tuya. Prueba otra vez en unos minutos.",
        "el servicio está fallando ahora mismo", True)),
    ("provider_rate_limited", re.compile(
        r".{1,120}? (?:rate-limited every one of \d+ attempts|is rate-limiting requests right now)"), (
        "Tu servicio de IA no acepta más mensajes por ahora: puede que llegaras a tu límite o que el modelo esté muy "
        "ocupado. Espera un rato o elige otro modelo.",
        "el servicio no acepta más mensajes por ahora", True)),
    ("provider_auth", re.compile(r".{1,120}? rejected your (?:API key|sign-in|saved sign-in), so the model can't be reached"), (
        "Tu servicio de IA no aceptó la clave o la cuenta. Conéctala otra vez en Configuración, "
        "paso «Inteligencia artificial».",
        "el servicio no aceptó la clave o la cuenta; conéctala otra vez en Configuración", False)),
    ("provider_credit", re.compile(r"(?:Billing or credits exhausted|Provider reported usage/credit exhaustion)"), (
        "Tu cuenta del servicio de IA se quedó sin saldo o llegó a su límite de uso. Revísala en la página del "
        "servicio o elige otro proveedor en Configuración.",
        "la cuenta del servicio se quedó sin saldo o llegó a su límite de uso", False)),
)


# Why a provider refused for its limit (HTTP 429), when its own words say it. A free OpenRouter model
# that everybody was using was told as «llegaste a su límite» (the owner's clean Windows, 2026-12-31).
_LIMIT_CAUSES: tuple[tuple[str, re.Pattern[str], tuple[str, str, bool]], ...] = (
    # Any free model counts towards it, so another free one does not help.
    ("provider_free_day_limit", re.compile(r"free-models-per-day"), (
        "Ya usaste los mensajes gratis de hoy en OpenRouter. El límite se renueva cada día; mientras tanto, "
        "elige otro proveedor o un modelo de pago.",
        "ya usaste los mensajes gratis de hoy en OpenRouter, y eso cuenta para todos sus modelos gratuitos", False)),
    ("provider_free_minute_limit", re.compile(r"free-models-per-min"), (
        "Fueron demasiados mensajes seguidos para un modelo gratuito. Espera un minuto y escríbeme otra vez.",
        "fueron demasiados mensajes seguidos para un modelo gratuito", True)),
    # OpenRouter's wrapper for the company behind the model: the person's account is fine.
    ("provider_model_busy", re.compile(
        r"Provider returned error|rate-limited upstream|upstream_provider_shared_pool", re.IGNORECASE), (
        "Ese modelo está lleno ahora mismo: lo usa mucha gente a la vez. Elige otro modelo o prueba en unos minutos.",
        "está lleno ahora mismo porque lo usa mucha gente a la vez", True)),
)


def limit_cause(text: str) -> tuple[str, tuple[str, str, bool]] | None:
    """The kind and Iris's words for a limit whose cause ``text`` names; None when it does not."""
    return next(((kind, copy) for kind, pattern, copy in _LIMIT_CAUSES if pattern.search(text or "")), None)


def provider_failure_notice(text: str) -> HermesNotice | None:
    """Hermes' own sentence for a provider that failed, as Iris says it; None for any other text."""
    raw = (text or "").strip()
    for kind, pattern, (spoken, error, retryable) in _PROVIDER_FAILURES:
        if pattern.match(raw):
            if kind == "provider_rate_limited" and (cause := limit_cause(raw)) is not None:
                kind, (spoken, error, retryable) = cause
            return HermesNotice(kind=kind, raw=raw, leading="", spoken=spoken, error=error, retryable=retryable)
    return None


# Hermes 1.0 (2026-12-08) moved some providers out of core into catalog plugins
# (``hermes_cli/left_core_migration``). A turn on such a provider without its plugin
# fails with an English hint that names a terminal command, for example::
#
#     Unknown provider 'copilot'.
#
#     GitHub Copilot moved out of core into the 'github-copilot' plugin: install it
#     with `hermes plugins install github-copilot`.
#
# The same lead opens its "installed but disabled / failed to load" variants and the
# migration's own notices ("... and its '<plugin>' plugin is not installed, so it is
# off", "is set up in this profile, but its '<plugin>' plugin ..."). IRIS installs
# nothing from the network on the user's PC, so the CLI hint means nothing here.
_LEFT_CORE = re.compile(
    r"(?P<label>[^\n`']{1,80}?) (?:moved out of core into the|moved out of core and its|"
    r"is set up in this profile, but its) '(?P<plugin>[a-z0-9][a-z0-9_.-]{0,63})' plugin"
    r"(?P<rest>[^\n]{0,400})"
)
# The plugins a person may know from IRIS's provider cards, by their IRIS names.
_LEFT_CORE_NAMES = {
    "google": "Google (Gemini)",
    "github-copilot": "GitHub Copilot",
}


def left_core_provider_notice(text: str) -> HermesNotice | None:
    """Hermes' «moved out of core» failure in ``text``, as Iris says it in Spanish.

    ``google`` (Gemini) is bundled in the IRIS build, so for it the text means the
    bundled copy did not load; any other plugin is simply not part of IRIS.
    """
    match = _LEFT_CORE.search(text or "")
    if match is None:
        return None
    plugin = match.group("plugin")
    name = _LEFT_CORE_NAMES.get(plugin) or match.group("label").strip()
    if plugin == "google" or "failed to load" in match.group("rest"):
        spoken = (f"No pude cargar {name} en el motor de IA. Reinicia IRIS; si sigue igual, "
                  "elige otro proveedor en Configuración, paso «Inteligencia artificial».")
        error = f"{name} no se pudo cargar en el motor de IA; reinicia IRIS o elige otro proveedor en Configuración"
    else:
        spoken = (f"{name} ya no viene dentro del motor de IA y esta versión de IRIS no lo incluye. "
                  "Elige otro proveedor en Configuración, paso «Inteligencia artificial».")
        error = (f"{name} ya no viene dentro del motor de IA y esta versión de IRIS no lo incluye; "
                 "elige otro proveedor en Configuración")
    return HermesNotice(kind="provider_left_core", raw=(text or "").strip(), leading="",
                        spoken=spoken, error=error, retryable=False)


def is_interrupted_text(content: str) -> bool:
    """Hermes' own text for a turn it interrupted (never the model's answer)."""
    return bool(_INTERRUPTED.match((content or "").strip()))


def notice_reply(notice: HermesNotice) -> dict:
    """Iris's reply for a turn that ended with ``notice``.

    ``_provider_error`` follows the bridge's existing internal field: the
    original text stays there and in the logs, never in what is shown or said.
    """
    return {
        "texto_hablado": notice.spoken,
        "emocion": NOTICE_EMOTION,
        "animacion_virtual": NOTICE_ANIMATION,
        "_provider_error": {
            "kind": "no_reply",
            "reason": notice.kind,
            "retryable": notice.retryable,
            "raw": notice.raw[:240],
        },
    }
