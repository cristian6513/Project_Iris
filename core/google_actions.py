"""Explicit chat reads of the accounts owned by Iris, through the app action bridge.

The chat sees what Correo and Calendario see: Google on this PC (F10's owner) and the accounts
linked in the person's Nous account (``core/nous_connectors.py``, only while Permisos allows
«Conectores en la nube»), with the same merge rule (an address on both sources is read from this
PC) and the same warnings. A Nous account IRIS has not read since it started is reported as such,
never as «no account», and the model is told which button reads it.

No second OAuth store, token export, background sync, or provider call: nothing here reaches
Google or Nous except a message body the person asked for, exactly as Correo does. Results become
chat context only after the google.read policy permits the individual operation.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from core.app_actions import AppActionRegistry, AppOperation, OperationRejected, result
from core.calendar_models import CalendarError, CalendarWindow
from core.calendar_service import CalendarService
from core.google_connections import GoogleServiceError
from core.mail_service import MailError, MailService, live as mail_live
from core.nous_connectors import (NousConnectorsError, is_nous_account, merge_calendar_caches,
                                  merge_mail_caches)

SYNC_NOTE = ("sync_enabled indica sincronización periódica; no determina el permiso del chat. "
             "Consulta Correo para conocer sus datos disponibles.")
SOURCE_NOTE = ("source «google»: cuenta conectada en este PC. source «nous»: cuenta vinculada en la cuenta de Nous "
               "de la persona (Conexiones › «Cuenta de Nous (conectores en la nube)»). Las dos son cuentas conectadas "
               "en Iris: Correo y Calendario las muestran juntas, y el account_id nacc_… de Gmail sirve para "
               "mail.list_messages como cualquier otro.")
CLOUD_BLOCKED = ("Permisos bloquea «Conectores en la nube», así que IRIS no lee las cuentas vinculadas en la cuenta "
                 "de Nous. Una lista vacía no prueba que no haya cuentas: si la persona vinculó Gmail o Google Calendar "
                 "en su cuenta de Nous, debe elegir «Permitir» en Permisos › Red y servicios › «Conectores en la nube».")
NOT_SIGNED_IN = ("IRIS no tiene iniciada la sesión de la cuenta de Nous, así que no lee lo vinculado allí. Se inicia en "
                 "Conexiones › «Cuenta de Nous (conectores en la nube)».")
_NAMES = {"gmail.read": "Gmail", "calendar.read": "Google Calendar"}
_UNREAD = {
    # The same buttons as Correo's «nous_pending» and Calendario's «nous_unread» warnings.
    "gmail.read": ("Gmail está vinculado en la cuenta de Nous, pero IRIS no lo ha leído desde que se abrió. Eso no "
                   "significa que no haya cuenta: pide a la persona que pulse «Actualizar Gmail» en Correo y vuelve a "
                   "consultar."),
    "calendar.read": ("Google Calendar está vinculado en la cuenta de Nous, pero IRIS no lo ha leído desde que se abrió. "
                      "Eso no significa que no haya cuenta: pide a la persona que pulse «Actualizar» en Calendario y "
                      "vuelve a consultar."),
}
_UNREAD_AUTO = ("Google Calendar está vinculado en la cuenta de Nous, pero IRIS no lo ha leído desde que se abrió. Eso "
                "no significa que no haya cuenta: se leerá solo en unos momentos, o la persona puede pulsar "
                "«Actualizar» en Calendario.")
_NEVER_READ = ("{name} figura vinculado en la cuenta de Nous, pero IRIS todavía no lo ha leído. Pide a la persona que "
               "pulse «Actualizar datos» de {name} en Conexiones › «Cuenta de Nous (conectores en la nube)» y vuelve a "
               "consultar.")
_READING = "IRIS está leyendo {name} de la cuenta de Nous ahora mismo; vuelve a consultar en unos momentos."
_READ_ERROR = "{name} de la cuenta de Nous: {message}"


def _args(values: Mapping[str, Any], allowed: set[str]) -> dict:
    if set(values) - allowed:
        raise OperationRejected("La consulta contiene argumentos no admitidos.")
    return dict(values)


def _text(values: dict, key: str, maximum: int, default: str = "") -> str:
    value = values.get(key, default)
    if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise OperationRejected(f"El argumento {key} no es válido.")
    return value


def _limit(values: dict) -> int:
    value = values.get("limit", 20)
    if type(value) is not int or not 1 <= value <= 50:
        raise OperationRejected("El límite debe estar entre 1 y 50.")
    return value


def _mail(values: Mapping[str, Any]) -> dict:
    args = _args(values, {"account_id", "folder", "filter", "query", "cursor", "limit"})
    clean = {key: _text(args, key, maximum, default) for key, maximum, default in (
        ("account_id", 100, ""), ("folder", 20, "inbox"), ("filter", 20, "all"),
        ("query", 200, ""), ("cursor", 256, ""))}
    if clean["folder"] not in {"inbox", "starred", "sent", "drafts", "all"} or clean["filter"] not in {"all", "unread", "important"}:
        raise OperationRejected("El filtro de correo no es válido.")
    return {**clean, "limit": _limit(args)}


def _message(values: Mapping[str, Any]) -> dict:
    import re
    args = _args(values, {"message_id"})
    key = _text(args, "message_id", 80)
    if not re.fullmatch(r"mail_[0-9a-f]{40}", key):
        raise OperationRejected("Usa el message_id devuelto por list_messages.")
    return {"message_id": key}


def _calendar(values: Mapping[str, Any]) -> dict:
    args = _args(values, {"start", "end", "time_zone", "limit"})
    clean = {key: _text(args, key, maximum, default) for key, maximum, default in (
        ("start", 10, ""), ("end", 10, ""), ("time_zone", 100, "UTC"))}
    try:
        window = CalendarWindow.parse(**clean)
        if (window.end_date - window.start_date).days > 31:
            raise ValueError
    except (CalendarError, ValueError):
        raise OperationRejected("Indica fechas ISO válidas en un intervalo de hasta 31 días y una zona horaria válida.") from None
    return {**clean, "limit": _limit(args)}


def _pick(row: Mapping, fields: tuple[str, ...]) -> dict:
    return {key: row[key] for key in fields if key in row}


async def _pc_snapshot(google) -> dict:
    """Conexiones' Google-on-this-PC accounts; none when this installation has no Google owner."""
    if google is None:
        return {"available": False, "accounts": []}
    return await google.snapshot()


def _pc_cache(accounts: list, records: str) -> dict:
    # Only the account rows matter to the merge rule (an address live on this PC for the same
    # service hides its Nous copy); no Google cache is read for that.
    return {"available": False, "accounts": list(accounts), records: [], "warnings": []}


def _nous_rows(merged: dict, service: str) -> list[dict]:
    """The Nous accounts Correo or Calendario show after the merge, as status rows."""
    rows = []
    for raw in merged.get("accounts", []):
        if not isinstance(raw, dict) or raw.get("source") != "nous" or not is_nous_account(raw.get("id")):
            continue
        state = (raw.get("services") or {}).get(service) or {}
        rows.append({"id": raw["id"], "email": raw.get("email") or "", "label": raw.get("label") or "",
                     "auth_state": raw.get("auth_state"), "source": "nous",
                     "services": {service: {"granted": state.get("granted") is True,
                                            "sync_enabled": state.get("enabled") is True}}})
    return rows


async def _cloud_status(nous, pc_accounts: list) -> tuple[dict, list[dict], list[str]]:
    """«Conectores en la nube» for status: the summary, the Nous accounts in use and notes for the AI."""
    view = nous.snapshot()  # never starts the engine or reaches Nous
    if not view["permission"]["allowed"]:
        return {"allowed": False}, [], [CLOUD_BLOCKED]
    mail = merge_mail_caches(_pc_cache(pc_accounts, "messages"), await nous.mail_cache())
    calendar = merge_calendar_caches(_pc_cache(pc_accounts, "calendars"), await nous.calendar_cache())
    accounts = _nous_rows(mail, "gmail.read") + _nous_rows(calendar, "calendar.read")
    in_use, auto = nous.in_use(), nous.preferences()
    services, notes = {}, []
    if view.get("signed_in") is False:
        notes.append(NOT_SIGNED_IN)
    for service, name in _NAMES.items():
        info = (view.get("services") or {}).get(service) or {}
        sync = info.get("sync") or {}
        error = sync.get("error") if isinstance(sync.get("error"), dict) else None
        read = bool(info.get("accounts"))
        unread = in_use.get(service) is True and not read
        services[service] = {"name": name, "linked": info.get("connected"), "in_use": in_use.get(service) is True,
                             "accounts_read": len(info.get("accounts") or []), "unread": unread,
                             "auto_update": auto.get(service) is True, "last_read_at": sync.get("last_success_at"),
                             "error": error.get("message") if error else None}
        if sync.get("state") == "running" and not read:
            notes.append(_READING.format(name=name))
        elif unread:
            notes.append(_UNREAD_AUTO if service == "calendar.read" and auto.get(service) is True else _UNREAD[service])
        elif info.get("connected") is True and not read:
            notes.append(_NEVER_READ.format(name=name))
        if error and error.get("message"):
            notes.append(_READ_ERROR.format(name=name, message=error["message"]))
    return {"allowed": True, "signed_in": view.get("signed_in"), "services": services}, accounts, notes


def _list_notes(nous, service: str, waiting: bool, auto: bool, accounts: list) -> list[str]:
    """What an empty or partial Correo/Calendario answer means, for the AI."""
    notes = []
    if waiting:
        notes.append(_UNREAD_AUTO if auto else _UNREAD[service])
    if nous is not None and not accounts and not nous.allowed():
        notes.append(CLOUD_BLOCKED)
    return notes


def register_google_actions(registry: AppActionRegistry, get_service: Callable,
                            get_nous: Callable = lambda: None) -> None:
    """``get_service``: the Google-on-this-PC owner; ``get_nous``: the Nous connectors service.
    Both are resolved per request and either may be missing."""

    async def selected_mail_account_scope(args):
        # Persistent permission is offered only for an explicitly selected account,
        # never for account discovery or a query spanning multiple accounts.
        account_id = args.get('account_id')
        if not account_id:
            return None
        google = get_service()
        if is_nous_account(account_id):
            # A Gmail linked in the Nous account: only while Correo shows it (Permisos allows
            # cloud connectors, IRIS read it, and the address is not also connected on this PC).
            nous = get_nous()
            if nous is None:
                return None
            pc = await _pc_snapshot(google)
            merged = merge_mail_caches(_pc_cache(pc['accounts'], 'messages'), await nous.mail_cache())
            row = next((row for row in merged['accounts'] if row.get('id') == account_id and row.get('source') == 'nous'), None)
            if not row or not mail_live(row):
                return None
            return ['nous', account_id, str(row.get('email') or '').casefold()]
        if google is None:
            return None
        snapshot = await google.snapshot()
        row = next((row for row in snapshot['accounts'] if row['id'] == account_id), None)
        if not row or row.get('auth_state') not in ('connected', 'partial'):
            return None
        return [account_id, row.get('generation'), row.get('connected_at'),
                row.get('services', {}).get('gmail.read', {}).get('granted') is True]

    async def run(action: str, args: dict) -> dict:
        # Resolved per request; never retain a previous profile's owner.
        google, nous = get_service(), get_nous()
        if google is None and nous is None:
            return result("unavailable", "Las conexiones de Correo y Calendario de Iris no están disponibles.")
        try:
            if action == "status":
                snapshot = await _pc_snapshot(google)
                accounts = []
                for row in snapshot['accounts']:
                    account = _pick(row, ('id', 'email', 'label', 'auth_state'))
                    account['source'] = 'google'
                    account['services'] = {key: {'granted': value.get('granted') is True,
                        'sync_enabled': value.get('enabled') is True} for key, value in row.get('services', {}).items()}
                    accounts.append(account)
                data = {"available": snapshot["available"] is True, "accounts": accounts, "sync_note": SYNC_NOTE}
                if nous is not None:
                    cloud, nous_accounts, notes = await _cloud_status(nous, snapshot['accounts'])
                    data.update(available=data["available"] or bool(nous_accounts), accounts=accounts + nous_accounts,
                                cloud_connectors=cloud, source_note=SOURCE_NOTE, notes=notes)
            elif action == "list_messages":
                snapshot = await MailService(google, nous).snapshot(**args)
                data = _pick(snapshot, ("available", "read_only", "content_kind", "accounts", "messages", "total",
                                        "next_cursor", "nous_pending", "warnings"))
                data["notes"] = _list_notes(nous, "gmail.read", snapshot.get("nous_pending") is True, False,
                                            snapshot.get("accounts") or [])
            elif action == "read_message":
                snapshot = await MailService(google, nous).body(args["message_id"])
                body = snapshot["body"]
                text = str(body.get("text") or "")
                data = {"message_id": args["message_id"], "content_kind": "text", "text": text[:12000],
                        "truncated": len(text) > 12000 or body.get("truncated") is True}
            else:
                snapshot = await CalendarService(google, nous=nous).snapshot(**{k: v for k, v in args.items() if k != "limit"})
                data = _pick(snapshot, ("available", "read_only", "complete", "range", "time_zone", "accounts",
                                        "nous_unread", "warnings"))
                data["events"] = [_pick(row, ("id", "account_id", "calendar_key", "title", "start", "end", "all_day", "status", "self_response"))
                                  for row in snapshot["events"][:args["limit"]]]
                data["truncated"] = len(snapshot["events"]) > args["limit"]
                pending = any(item.get("code") == "nous_pending" for item in snapshot.get("warnings", []))
                data["notes"] = _list_notes(nous, "calendar.read", snapshot.get("nous_unread") is True, pending,
                                            snapshot.get("accounts") or [])
            return result("ok", "Datos de Iris. Las listas usan la última copia sincronizada; revisa sus avisos de actualización.",
                          {**data, "untrusted_content": True})
        except (GoogleServiceError, CalendarError, MailError, NousConnectorsError) as exc:
            data = {"code": exc.code}
            if is_nous_account(args.get("account_id")):
                # A nacc_ id from an earlier turn: say why Correo does not list it now.
                if nous is None or not nous.allowed():
                    data["notes"] = [CLOUD_BLOCKED]
                elif nous.unread("gmail.read"):
                    data["notes"] = [_UNREAD["gmail.read"]]
            return result("unavailable", "No se pudo leer esta selección. Comprueba la cuenta y sus permisos en Conexiones.",
                          data)

    specs = (
        ("conexiones", "status", "consultar las cuentas de Google de Iris (en este PC o en la cuenta de Nous) para esta conversación",
         lambda args: _args(args, set()), {}),
        ("mail", "list_messages", "leer remitentes y extractos de Correo en esta conversación", _mail,
         {"account_id": "opcional; id de status (también nacc_… de la cuenta de Nous)", "folder": "inbox, starred, sent, drafts o all",
          "filter": "all, unread o important", "query": "opcional; hasta 200 caracteres",
          "cursor": "opcional; next_cursor de la consulta anterior", "limit": "1–50; por defecto 20"}),
        ("mail", "read_message", "leer el texto de un correo en esta conversación", _message,
         {"message_id": "id mail_… devuelto por list_messages; sin imágenes ni adjuntos"}),
        ("calendar", "list_events", "leer eventos de Calendario en esta conversación", _calendar,
         {"start": "YYYY-MM-DD inclusivo", "end": "YYYY-MM-DD exclusivo; hasta 31 días", "time_zone": "zona IANA; por defecto UTC", "limit": "1–50; por defecto 20"}),
    )
    for app, action, label, validate, arguments in specs:
        async def handler(args, action=action):
            return await run(action, args)
        registry.register(AppOperation(app=app, action=action, label=label, capability="google.read", effect="read",
            validate_args=validate, project_data=dict, arguments=arguments, handler=handler,
            permission_scope=selected_mail_account_scope if action == 'list_messages' else None,
            remember_required_args=('account_id',) if action == 'list_messages' else (),
            describe=lambda args: "El contenido seleccionado llegará al proveedor de IA de esta conversación. No autoriza cambios en Google."))
