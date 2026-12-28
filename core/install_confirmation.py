"""Installing a Store app needs a click in a Windows dialog (audit H07, 2026-12-08).

Store apps run as JavaScript modules in Iris' own page. A «Solo interfaz» app can call every
local route that page can call, and press any button the page draws (``element.click()``),
including Iris Store's «Instalar» and Iris' own dialogs. So no confirmation drawn in the page,
and no token handed to the page, proves that the person clicked. A Windows message box is
drawn by Windows, outside the page: no script in Iris can press it.

Core shows it when ``/api/app-packages/install`` arrives, and installs only after «Aceptar».
The text comes from the package Core checked, never from the request. One box at a time: an
app cannot stack them. Without Windows (Linux, the container) there is no box, and Core
installs nothing.

Plugins of the engine's catalog (``core.engine_plugins``) ask the same way before they are
installed and before they are enabled (``PluginRequest``): the text comes from the reviewed
catalog entry and Iris' own record, never from the request. Iris shares one instance between
apps and plugins, so there is still one box at a time.

Uninstalling an app together with its data asks here too (``UninstallRequest``, audit 2026-12-20):
otherwise one app could erase another and everything it had saved.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

logger = logging.getLogger("IRIS.install_confirmation")

TIMEOUT_S = 120.0
TITLE = "IRIS OS: confirma la instalación"
ENABLE_TITLE = "IRIS OS: confirma la activación"
ERASE_TITLE = "IRIS OS: confirma el borrado"
# Win32: OK/Cancel buttons, warning icon, «Cancelar» as the default, on top of other windows.
MB_OKCANCEL, MB_ICONWARNING, MB_DEFBUTTON2 = 0x1, 0x30, 0x100
MB_SETFOREGROUND, MB_TOPMOST, IDOK, WM_CLOSE = 0x10000, 0x40000, 1, 0x0010

# show(title, text, stop) -> True only for «Aceptar». It blocks until the person answers;
# when ``stop`` is set it closes the box, which counts as «Cancelar».
Show = Callable[[str, str, threading.Event], bool]


@dataclass(frozen=True, slots=True)
class InstallRequest:
    name: str
    version: str
    update: bool
    python: bool
    skill: bool
    app_open: bool = False
    included: bool = False  # it comes with IRIS (core.included_games)


@dataclass(frozen=True, slots=True)
class PluginRequest:
    """A plugin of the engine's reviewed catalog: ``action`` is ``install`` or ``enable``."""

    title: str
    version: str
    action: str
    tier: str = ""
    tools: int = 0
    hooks: int = 0
    middleware: int = 0


@dataclass(frozen=True, slots=True)
class UninstallRequest:
    """An installed app that goes away with its data."""

    name: str
    version: str


def _plain(value: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = "".join(char for char in text if char.isprintable())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def plugin_dialog_text(request: PluginRequest) -> str:
    """Short sentences, from the reviewed catalog entry and Iris' record only."""
    name, version = _plain(request.title, 60), _plain(request.version, 24)
    origin = {"official": "oficial", "verified": "verificado"}.get(request.tier, "")
    label = f"el plugin {origin} del motor de IA" if origin else "el plugin del motor de IA"
    if request.action == "enable":
        lines = [f"¿Activar {label} «{name}» {version}?".replace("  ", " "), "",
                 "Su código se ejecutará dentro del motor de IA con acceso completo: puede leer y "
                 "cambiar tus archivos, tus claves y tus conversaciones, como el propio motor."]
        hooks = []
        if request.hooks:
            hooks.append(f"{request.hooks} gancho(s) (hooks)")
        if request.middleware:
            hooks.append(f"{request.middleware} middleware")
        lines.append("Permisos solo puede bloquear sus herramientas. Sus ganchos (hooks) y su middleware "
                     "no se pueden limitar: solo desactivar el plugin los apaga."
                     + (f" Este plugin declara {' y '.join(hooks)}." if hooks else ""))
        lines += ["No descarga paquetes de Python.", "",
                  "Si no lo pediste tú en Permisos, pulsa Cancelar."]
        return "\n".join(lines)
    lines = [f"¿Instalar {label} «{name}» {version}?".replace("  ", " "), "",
             "Descarga su código desde GitHub, en la versión exacta que revisó el catálogo.",
             "No se descargan paquetes de Python: si el plugin los necesita, IRIS no lo instala y te avisa.",
             "Se instala desactivado. Para usarlo, actívalo después en Permisos.",
             "Cuando lo actives tendrá acceso completo, como el motor de IA: tus archivos, tus claves y "
             "tus conversaciones.", "",
             "Si no lo pediste tú en Iris Store, pulsa Cancelar."]
    return "\n".join(lines)


def dialog_title(request: InstallRequest | PluginRequest | UninstallRequest) -> str:
    if isinstance(request, UninstallRequest):
        return ERASE_TITLE
    return ENABLE_TITLE if isinstance(request, PluginRequest) and request.action == "enable" else TITLE


def dialog_text(request: InstallRequest | PluginRequest | UninstallRequest) -> str:
    """Short sentences, from the checked package only."""
    if isinstance(request, UninstallRequest):
        return "\n".join([
            f"¿Desinstalar la app «{_plain(request.name, 60)}» {_plain(request.version, 24)} y borrar sus datos?", "",
            "Se quitarán la app, sus widgets y su acceso del inicio.",
            "Lo que guardó en este equipo se borrará y no se puede recuperar.", "",
            "Si no lo pediste tú en Iris Store, pulsa Cancelar."])
    if isinstance(request, PluginRequest):
        return plugin_dialog_text(request)
    name, version = _plain(request.name, 60), _plain(request.version, 24)
    lines = [f"¿{'Actualizar' if request.update else 'Instalar'} la app «{name}» {version}?", ""]
    if request.python:
        lines.append("Ejecuta Python con tus permisos de Windows. Puede leer y cambiar tus "
                     "archivos, como cualquier programa que instales.")
    else:
        lines.append("Funciona dentro de Iris, con el mismo acceso que Iris: puede leer tu correo "
                     "y tus conversaciones, y pedir acciones al motor de IA.")
    if request.skill:
        lines.append("También añade una skill para que Iris sepa usarla.")
    if request.app_open:
        lines.append("Está abierta: se reiniciará y perderás lo que no hayas guardado en ella.")
    lines += ["", "Esta app viene con IRIS: no se descarga nada." if request.included
              else "Instala solo apps de personas en las que confíes.",
              "Si no lo pediste tú en Iris Store, pulsa Cancelar."]
    return "\n".join(lines)


def _windows_message_box(title: str, text: str, stop: threading.Event) -> bool:
    """A Windows message box on top of other windows; «Cancelar» is the default button."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                   wintypes.UINT]
    user32.MessageBoxW.restype = ctypes.c_int
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumThreadWindows.argtypes = [wintypes.DWORD, enum_proc, wintypes.LPARAM]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                    wintypes.LPARAM]

    thread_id = kernel32.GetCurrentThreadId()
    answered = threading.Event()

    def close(hwnd: int, _lparam: int) -> bool:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        return True

    callback = enum_proc(close)

    def closer() -> None:
        stop.wait()
        # The box may not exist yet when ``stop`` arrives: keep asking it to close until it has.
        while not answered.is_set():
            user32.EnumThreadWindows(thread_id, callback, 0)
            answered.wait(0.2)

    threading.Thread(target=closer, name="iris-install-confirm-close", daemon=True).start()
    try:
        flags = MB_OKCANCEL | MB_ICONWARNING | MB_DEFBUTTON2 | MB_SETFOREGROUND | MB_TOPMOST
        return bool(user32.MessageBoxW(None, text, title, flags) == IDOK)
    finally:
        answered.set()
        stop.set()


def default_show() -> Show | None:
    """The Windows box, looked up when asked (tests replace it), or None without Windows."""
    return _windows_message_box if sys.platform == "win32" else None


_DEFAULT = object()


class InstallConfirmation:
    """Ask the person in a Windows dialog. ``ask`` returns yes, no, timeout, busy or unavailable.

    ``show=None`` means there is no way to ask (so nothing installs); by default the Windows box.
    """

    def __init__(self, show: Show | None | object = _DEFAULT, *,
                 timeout_s: float = TIMEOUT_S) -> None:
        self._show = show
        self.timeout_s = timeout_s
        self._pending = False
        self._lock = threading.Lock()

    @property
    def pending(self) -> bool:
        return self._pending

    async def ask(self, request: InstallRequest | PluginRequest | UninstallRequest) -> str:
        chosen = default_show() if self._show is _DEFAULT else self._show
        if chosen is None:
            return "unavailable"
        show = cast(Show, chosen)
        with self._lock:
            if self._pending:
                return "busy"
            self._pending = True
        loop = asyncio.get_running_loop()
        answer: asyncio.Future[Any] = loop.create_future()
        stop = threading.Event()
        text, title = dialog_text(request), dialog_title(request)

        def settle(value: bool | None) -> None:
            if not answer.done():
                answer.set_result(value)

        def run() -> None:
            value: bool | None
            try:
                value = bool(show(title, text, stop))
            except Exception:  # no box means no yes
                logger.warning("The install confirmation could not be shown", exc_info=True)
                value = None
            finally:
                with self._lock:
                    self._pending = False  # only once the box is really gone
            loop.call_soon_threadsafe(settle, value)

        threading.Thread(target=run, name="iris-install-confirm", daemon=True).start()
        try:
            value = await asyncio.wait_for(asyncio.shield(answer), self.timeout_s)
        except TimeoutError:
            stop.set()
            return "timeout"
        except asyncio.CancelledError:
            stop.set()
            raise
        if value is None:
            return "unavailable"
        return "yes" if value else "no"
