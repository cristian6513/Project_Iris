"""Private API of Conexiones' «Cuenta de Nous» (this PC only).

Every route that reaches the engine or Nous is refused while Permisos blocks «Conectores en la
nube». Reading the state (GET) never starts the engine. «Dejar de usar en IRIS» (POST /stop, with
``confirm``) forgets what was read and also sets that permission to Bloquear, through Core's own
Permisos path (``block_cloud``), so the AI engine stops using the linked apps as well.

The Nous sign-in reuses IRIS' existing device-code flow (``wizard/provider_auth.py``): the person
approves a code in the browser, the engine stores the session, and the chat's AI provider does not
change.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from core.calendar_api import _PrivateRoute
from core.google_api import require_local_peer
from core.nous_connectors import ERRORS, SERVICES, NousConnectorsError, NousConnectorsService, local_emails

logger = logging.getLogger(__name__)

_PRIVATE = {"Cache-Control": "no-store, private"}
_STATUS = {"permission_blocked": 403, "invalid_request": 422, "not_found": 404, "busy": 409,
           "unavailable": 503, "confirm_required": 409}


class ServiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service: str = Field(max_length=32)


class ServicesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    services: list[str] = Field(max_length=len(SERVICES))


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    services: list[str] | None = Field(default=None, max_length=len(SERVICES))


class StopRequest(BaseModel):
    """«Dejar de usar en IRIS» changes Permisos, so it is confirmed like a change made there."""
    model_config = ConfigDict(extra="forbid", strict=True)
    confirm: bool = False


def _answer(payload: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status, headers=_PRIVATE)


def _refused(code: str, message: str | None = None) -> JSONResponse:
    text = message or ERRORS.get(code) or "Las conexiones de Nous no están disponibles en esta instalación."
    return _answer({"error": {"code": code, "message": text}}, _STATUS.get(code, 409))


_SIGN_IN_ERRORS = {
    "cancelled": "Inicio de sesión cancelado.",
    "expired": "El tiempo para autorizar terminó. Vuelve a pulsar «Iniciar sesión en Nous».",
    "denied": "La autorización fue rechazada. Puedes volver a intentarlo.",
    "not_installed": "El motor de IA no está disponible. Repara IRIS para iniciar sesión.",
    "unsupported_runtime": "La versión del motor de IA incluida no ofrece este inicio de sesión.",
    "not_persisted": "El inicio de sesión terminó, pero no se guardó. Vuelve a intentarlo.",
}


def _sign_in_public(raw: dict) -> dict:
    """Only what the window needs: the state, the code to type and the https page to open."""
    status = raw.get("status") if raw.get("status") in ("starting", "pending", "approved", "error", "cancelled") else "error"
    result = {"id": str(raw.get("session_id") or "")[:64], "status": status}
    url = raw.get("url")
    if status == "pending" and isinstance(url, str) and url.startswith("https://") and len(url) <= 2000:
        result.update(url=url, user_code=str(raw.get("user_code") or "")[:64], expires_at=raw.get("expires_at"))
    if status in ("error", "cancelled"):
        code = raw.get("code") or status
        result["error"] = {"code": code, "message": _SIGN_IN_ERRORS.get(code, "Nous no pudo completar el inicio de "
                                                                                 "sesión. Vuelve a intentarlo.")}
    return result


def create_nous_router(get_service: Callable[[], NousConnectorsService | None],
                       get_google: Callable[[], Any] = lambda: None,
                       sign_in_factory: Callable[[], Any] | None = None,
                       block_cloud: Callable[[], Awaitable[dict]] | None = None) -> APIRouter:
    """``block_cloud``: Core's «Conectores en la nube» → Bloquear (store, caches, the engine's blocks);
    it answers ``{"changed": bool, "engine": str | None}``. Without it, «Dejar de usar» only forgets."""
    router = APIRouter(prefix="/api/connections/nous", dependencies=[Depends(require_local_peer)],
                       route_class=_PrivateRoute)
    holder: dict[str, Any] = {}

    def service() -> NousConnectorsService:
        value = get_service()
        if value is None:
            raise NousConnectorsError("provider_error")
        return value

    async def snapshot(value: NousConnectorsService) -> dict:
        google = get_google()
        emails: frozenset[str] = frozenset()
        if google is not None:
            try:
                emails = local_emails(await google.snapshot())
            except Exception:
                emails = frozenset()  # a busy or closed Google owner only hides the «ya en este PC» hint
        return value.snapshot(emails)

    def sign_in():
        if "auth" not in holder:
            if sign_in_factory is not None:
                holder["auth"] = sign_in_factory()
            else:
                from wizard.provider_auth import ProviderAuth

                holder["auth"] = ProviderAuth()
        return holder["auth"]

    async def guarded(work):
        try:
            return await work()
        except NousConnectorsError as exc:
            if get_service() is None:
                return _refused("unavailable")
            return _refused(exc.code)

    @router.get("")
    async def state():
        async def work():
            return _answer(await snapshot(service()))
        return await guarded(work)

    @router.post("/check")
    async def check():
        async def work():
            value = service()
            await value.check()
            return _answer(await snapshot(value))
        return await guarded(work)

    @router.post("/connect")
    async def connect(body: ServiceRequest):
        async def work():
            value = service()
            await value.connect(body.service)
            return _answer(await snapshot(value))
        return await guarded(work)

    @router.post("/connect/cancel")
    async def cancel_connect():
        async def work():
            value = service()
            value.cancel_pending()
            return _answer(await snapshot(value))
        return await guarded(work)

    @router.patch("/services")
    async def services(body: ServicesRequest):
        async def work():
            value = service()
            value.set_auto(body.services)
            return _answer(await snapshot(value))
        return await guarded(work)

    @router.post("/sync")
    async def sync(body: SyncRequest):
        async def work():
            value = service()
            value.request_sync(body.services)
            return _answer(await snapshot(value), 202)
        return await guarded(work)

    @router.post("/stop")
    async def stop(body: StopRequest):
        async def work():
            if body.confirm is not True:
                return _refused("confirm_required", "Confirma «Dejar de usar en IRIS» en el diálogo de IRIS.")
            value = service()
            value.stop_using()
            stopped: dict[str, Any] = {"blocked": False, "engine": None}
            if block_cloud is not None:
                try:
                    outcome = await block_cloud()
                    engine = outcome.get("engine") if isinstance(outcome, dict) else None
                    stopped = {"blocked": True, "engine": engine[:300] if isinstance(engine, str) and engine else None}
                except Exception:
                    # Said to the person; what was read is forgotten either way.
                    logger.warning("«Dejar de usar en IRIS» could not block cloud connectors in Permisos", exc_info=True)
            return _answer({**await snapshot(value), "stopped": stopped})
        return await guarded(work)

    @router.post("/sign-in")
    async def start_sign_in():
        async def work():
            value = service()
            value._require_allowed()  # signing in to Nous is part of connecting: Permisos first
            try:
                return _answer(_sign_in_public(await sign_in().start("nous")))
            except HTTPException as exc:
                return _refused("busy" if exc.status_code == 409 else "invalid_request", str(exc.detail))
        return await guarded(work)

    @router.get("/sign-in/{session_id}")
    async def poll_sign_in(session_id: str):
        async def work():
            service()._require_allowed()
            try:
                return _answer(_sign_in_public(sign_in().get(session_id).public()))
            except HTTPException:
                return _refused("not_found", "Este inicio de sesión ya no está disponible. Vuelve a empezar.")
        return await guarded(work)

    @router.post("/sign-in/{session_id}/cancel")
    async def cancel_sign_in(session_id: str):
        async def work():
            service()
            try:
                return _answer(_sign_in_public(await sign_in().cancel(session_id)))
            except HTTPException:
                return _refused("not_found", "Este inicio de sesión ya no está disponible.")
        return await guarded(work)

    return router
