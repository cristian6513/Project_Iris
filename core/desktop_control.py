"""Windows desktop control for core.desktop_actions: media keys and top-level windows.

Win32 through ctypes and nothing else: no shell, no command string, no new
dependency. What it can do is fixed here:

- press one of six system media keys (play/pause, next, previous, volume up,
  volume down, mute), the same keys a keyboard's media row sends;
- list the top-level windows the taskbar or Alt+Tab would show (title, app
  name, minimized or not, in front or not);
- minimize, restore, bring to the front or ask to close one of those windows.

It never moves the mouse, never types, never reads what a window shows and
never starts a program. ``WM_CLOSE`` is the window's own close button: the app
may ask to save, and Iris never answers for the person.

Some windows are never targets, whatever the permission says:

- IRIS's own windows (IRIS OS, the Companion, an IRIS page in a browser),
  because hiding them would hide IRIS's own dialogs;
- windows of programs running as administrator, which Windows itself shields
  from a normal program (and which are the delicate ones);
- Windows' own surfaces (taskbar, desktop, Start, lock and sign-in screens).

On any other system ``AVAILABLE`` is False and every call raises
``DesktopUnavailable``.
"""

from __future__ import annotations

import os
import re
import sys
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PureWindowsPath

AVAILABLE = sys.platform == "win32"

# Virtual-key codes of the media row (WinUser.h).
MEDIA_KEYS = {
    "play_pause": 0xB3,  # VK_MEDIA_PLAY_PAUSE
    "next": 0xB0,  # VK_MEDIA_NEXT_TRACK
    "previous": 0xB1,  # VK_MEDIA_PREV_TRACK
    "volume_up": 0xAF,  # VK_VOLUME_UP
    "volume_down": 0xAE,  # VK_VOLUME_DOWN
    "mute": 0xAD,  # VK_VOLUME_MUTE
}

TITLE_CHARS = 120
MAX_WINDOWS = 40

# IRIS's own programs (core.iris_install, core.companion_lifecycle, the dev desktop build).
IRIS_EXECUTABLES = frozenset({
    "iris", "iris-desktop", "iris-desktop-companion", "iris desktop companion",
})
# IRIS pages: the desktop window («Iris OS»), and Face, the Companion or the
# wizard opened in a browser during development («IRIS OS - …», «IRIS Companion»).
_IRIS_TITLE = re.compile(r"^(?:iris os|iris companion)(?:$|[\s\-–—:|·])", re.IGNORECASE)
# Windows' own surfaces, by window class and by program.
_SHELL_CLASSES = frozenset({
    "progman", "workerw", "shell_traywnd", "shell_secondarytraywnd",
    "windows.ui.core.corewindow", "foregroundstaging", "multitaskingviewframe",
    "xamlexplorerhostislandwindow", "taskmanagerwindow",
})
_SYSTEM_EXECUTABLES = frozenset({
    "textinputhost", "shellexperiencehost", "startmenuexperiencehost", "searchhost",
    "searchapp", "lockapp", "logonui", "consent", "credentialuibroker", "dwm",
    "winlogon", "taskmgr", "useroobebroker", "shellhost",
})

PROTECTED_REASONS = {
    "iris": "es una ventana de IRIS OS",
    "admin": "es de un programa que se ejecuta como administrador",
    "system": "es parte de Windows",
}


class DesktopUnavailable(RuntimeError):
    """This system offers no desktop control (not Windows, or Win32 refused)."""


@dataclass(frozen=True)
class Window:
    """One top-level window as the person sees it in the taskbar."""

    hwnd: int
    pid: int
    title: str
    app: str
    state: str  # "minimized", "maximized" or "normal"
    focused: bool
    protected: str = ""  # "", or a key of PROTECTED_REASONS

    @property
    def id(self) -> str:
        # The handle alone can be reused by another window later; with the process it cannot
        # point at a different program's window.
        return f"{self.hwnd}:{self.pid}"


def fold(text: str) -> str:
    """Case- and accent-insensitive form, for matching what the model wrote."""
    clean = unicodedata.normalize("NFKD", " ".join(str(text or "").split()))
    return "".join(ch for ch in clean if not unicodedata.combining(ch)).casefold()


def short_title(title: str) -> str:
    clean = " ".join(str(title or "").split())
    return clean if len(clean) <= TITLE_CHARS else clean[: TITLE_CHARS - 1].rstrip() + "…"


def protection(app: str, title: str, window_class: str, *, elevated: bool) -> str:
    """Why a window is never a target, or "" when it may be."""
    name = fold(app)
    if name in IRIS_EXECUTABLES or _IRIS_TITLE.match(" ".join(str(title or "").split())):
        return "iris"
    if fold(window_class) in _SHELL_CLASSES or name in _SYSTEM_EXECUTABLES:
        return "system"
    if elevated:
        return "admin"
    return ""


# ── Win32 ─────────────────────────────────────────────────────────────────

if AVAILABLE:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    try:
        _dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:  # pragma: no cover - every supported Windows has it
        _dwmapi = None

    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _declare(function, restype, *argtypes):
        function.restype = restype
        function.argtypes = list(argtypes)
        return function

    _EnumWindows = _declare(_user32.EnumWindows, wintypes.BOOL, _WNDENUMPROC, wintypes.LPARAM)
    _EnumChildWindows = _declare(_user32.EnumChildWindows, wintypes.BOOL,
                                 wintypes.HWND, _WNDENUMPROC, wintypes.LPARAM)
    _IsWindow = _declare(_user32.IsWindow, wintypes.BOOL, wintypes.HWND)
    _IsWindowVisible = _declare(_user32.IsWindowVisible, wintypes.BOOL, wintypes.HWND)
    _IsIconic = _declare(_user32.IsIconic, wintypes.BOOL, wintypes.HWND)
    _IsZoomed = _declare(_user32.IsZoomed, wintypes.BOOL, wintypes.HWND)
    _GetWindowTextLengthW = _declare(_user32.GetWindowTextLengthW, ctypes.c_int, wintypes.HWND)
    _GetWindowTextW = _declare(_user32.GetWindowTextW, ctypes.c_int,
                               wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _GetClassNameW = _declare(_user32.GetClassNameW, ctypes.c_int,
                              wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _GetWindowThreadProcessId = _declare(_user32.GetWindowThreadProcessId, wintypes.DWORD,
                                         wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _GetWindowLongW = _declare(_user32.GetWindowLongW, wintypes.LONG, wintypes.HWND, ctypes.c_int)
    _GetWindow = _declare(_user32.GetWindow, wintypes.HWND, wintypes.HWND, wintypes.UINT)
    _GetForegroundWindow = _declare(_user32.GetForegroundWindow, wintypes.HWND)
    _ShowWindowAsync = _declare(_user32.ShowWindowAsync, wintypes.BOOL, wintypes.HWND, ctypes.c_int)
    _SetForegroundWindow = _declare(_user32.SetForegroundWindow, wintypes.BOOL, wintypes.HWND)
    _BringWindowToTop = _declare(_user32.BringWindowToTop, wintypes.BOOL, wintypes.HWND)
    _AttachThreadInput = _declare(_user32.AttachThreadInput, wintypes.BOOL,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
    _PeekMessageW = _declare(_user32.PeekMessageW, wintypes.BOOL, ctypes.POINTER(wintypes.MSG),
                             wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT)
    _PostMessageW = _declare(_user32.PostMessageW, wintypes.BOOL,
                             wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    _GetCurrentThreadId = _declare(_kernel32.GetCurrentThreadId, wintypes.DWORD)
    _GetCurrentProcess = _declare(_kernel32.GetCurrentProcess, wintypes.HANDLE)
    _OpenProcess = _declare(_kernel32.OpenProcess, wintypes.HANDLE,
                            wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _CloseHandle = _declare(_kernel32.CloseHandle, wintypes.BOOL, wintypes.HANDLE)
    _QueryFullProcessImageNameW = _declare(_kernel32.QueryFullProcessImageNameW, wintypes.BOOL,
                                           wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                           ctypes.POINTER(wintypes.DWORD))
    _OpenProcessToken = _declare(_advapi32.OpenProcessToken, wintypes.BOOL,
                                 wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
    _GetTokenInformation = _declare(_advapi32.GetTokenInformation, wintypes.BOOL,
                                    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                    ctypes.POINTER(wintypes.DWORD))
    if _dwmapi is not None:
        _DwmGetWindowAttribute = _declare(_dwmapi.DwmGetWindowAttribute, ctypes.c_long,
                                          wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):  # only for the union's size: no mouse input is ever sent
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _SendInput = _declare(_user32.SendInput, wintypes.UINT, wintypes.UINT,
                          ctypes.POINTER(_INPUT), ctypes.c_int)

_INPUT_KEYBOARD = 1
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000
_GW_OWNER = 4
_DWMWA_CLOAKED = 14
_SW_MINIMIZE = 6
_SW_RESTORE = 9
_WM_CLOSE = 0x0010
_PM_NOREMOVE = 0x0000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_QUERY = 0x0008
_TOKEN_ELEVATION = 20


def _require() -> None:
    if not AVAILABLE:
        raise DesktopUnavailable("El control del escritorio solo existe en Windows.")


def _text(function, hwnd, size: int) -> str:
    buffer = ctypes.create_unicode_buffer(size + 1)
    function(hwnd, buffer, size + 1)
    return buffer.value


def _title(hwnd) -> str:
    length = _GetWindowTextLengthW(hwnd)
    return _text(_GetWindowTextW, hwnd, min(max(length, 0), 1024)) if length > 0 else ""


def _class_name(hwnd) -> str:
    return _text(_GetClassNameW, hwnd, 256)


def _foreground() -> int:
    return int(_GetForegroundWindow() or 0)


def _pid_of(hwnd) -> int:
    pid = wintypes.DWORD(0)
    _GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _process_handle(pid: int):
    return _OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid) if pid else None


def _image_stem(pid: int) -> str:
    """The program's file name without «.exe», or "" when Windows does not say."""
    handle = _process_handle(pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not _QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return PureWindowsPath(buffer.value).stem
    finally:
        _CloseHandle(handle)


def _elevated(pid: int) -> bool:
    """True for a program running as administrator, or one whose token Windows hides from us."""
    if pid == os.getpid():
        return False
    handle = _process_handle(pid)
    if not handle:
        return True  # not even its name: treat it as shielded
    token = wintypes.HANDLE()
    try:
        if not _OpenProcessToken(handle, _TOKEN_QUERY, ctypes.byref(token)):
            return True
        try:
            value = wintypes.DWORD(0)
            size = wintypes.DWORD(0)
            if not _GetTokenInformation(token, _TOKEN_ELEVATION, ctypes.byref(value),
                                        ctypes.sizeof(value), ctypes.byref(size)):
                return True
            return bool(value.value)
        finally:
            _CloseHandle(token)
    finally:
        _CloseHandle(handle)


def _cloaked(hwnd) -> bool:
    """Hidden by Windows on another virtual desktop or as a suspended app."""
    if _dwmapi is None:
        return False
    value = wintypes.DWORD(0)
    result = _DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    return result == 0 and value.value != 0


def _hosted_app_pid(hwnd, host_pid: int) -> int:
    """A Store app runs inside ApplicationFrameHost: its own process owns a child window."""
    found: list[int] = []

    def visit(child, _):
        pid = _pid_of(child)
        if pid and pid != host_pid:
            found.append(pid)
            return False
        return True

    _EnumChildWindows(hwnd, _WNDENUMPROC(visit), 0)
    return found[0] if found else host_pid


def _in_taskbar(hwnd) -> bool:
    """What Alt+Tab shows: visible, titled, not cloaked, not a tool or owned window."""
    if not _IsWindowVisible(hwnd) or _GetWindowTextLengthW(hwnd) <= 0 or _cloaked(hwnd):
        return False
    style = int(_GetWindowLongW(hwnd, _GWL_EXSTYLE)) & 0xFFFFFFFF
    if style & _WS_EX_APPWINDOW:
        return True
    return not (style & _WS_EX_TOOLWINDOW) and not _GetWindow(hwnd, _GW_OWNER)


def _describe(hwnd, foreground) -> Window | None:
    if not hwnd:
        return None
    pid = _pid_of(hwnd)
    title = _title(hwnd)
    if not pid or not title.strip():
        return None
    app = _image_stem(pid)
    if fold(app) == "applicationframehost":
        hosted = _hosted_app_pid(hwnd, pid)
        if hosted != pid:
            app = _image_stem(hosted) or app
    elevated = _elevated(pid)
    state = "minimized" if _IsIconic(hwnd) else "maximized" if _IsZoomed(hwnd) else "normal"
    handle = int(hwnd)
    return Window(
        hwnd=handle, pid=pid, title=short_title(title), app=app or "desconocida", state=state,
        focused=bool(foreground) and handle == int(foreground or 0),
        protected=protection(app, title, _class_name(hwnd), elevated=elevated),
    )


def list_windows() -> list[Window]:
    """The taskbar's windows, front to back, at most MAX_WINDOWS. Protected ones included."""
    _require()
    handles: list[int] = []

    def visit(hwnd, _):
        if hwnd and _in_taskbar(hwnd):
            handles.append(int(hwnd))
        return len(handles) < MAX_WINDOWS * 2

    if not _EnumWindows(_WNDENUMPROC(visit), 0):
        error = ctypes.get_last_error()
        if error:
            raise DesktopUnavailable("Windows no entregó la lista de ventanas.")
    foreground = _foreground()
    windows = [window for handle in handles if (window := _describe(handle, foreground)) is not None]
    return windows[:MAX_WINDOWS]


def current(window: Window) -> Window | None:
    """``window`` as it is now, or None when it closed or the handle went to another process."""
    _require()
    if not _IsWindow(window.hwnd) or _pid_of(window.hwnd) != window.pid or not _in_taskbar(window.hwnd):
        return None
    return _describe(window.hwnd, _foreground())


def _wait_for(check, timeout: float = 1.0, step: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if check():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(step)


def _target(window: Window) -> Window:
    """Re-read the window right before acting on it; never act on a protected one."""
    now = current(window)
    if now is None:
        raise LookupError("La ventana ya no está abierta.")
    if now.protected:
        raise PermissionError(PROTECTED_REASONS[now.protected])
    return now


def minimize(window: Window) -> bool:
    target = _target(window)
    _ShowWindowAsync(target.hwnd, _SW_MINIMIZE)
    return _wait_for(lambda: bool(_IsIconic(target.hwnd)))


def restore(window: Window) -> bool:
    target = _target(window)
    _ShowWindowAsync(target.hwnd, _SW_RESTORE)
    return _wait_for(lambda: not _IsIconic(target.hwnd))


def focus(window: Window) -> bool:
    """Restore if minimized and bring to the front. False when Windows kept another in front."""
    target = _target(window)
    if _IsIconic(target.hwnd):
        _ShowWindowAsync(target.hwnd, _SW_RESTORE)
        _wait_for(lambda: not _IsIconic(target.hwnd))
    # Windows lets a background program take the foreground only while its thread shares the
    # input state of the window in front; the thread needs a message queue for that.
    message = wintypes.MSG()
    _PeekMessageW(ctypes.byref(message), None, 0, 0, _PM_NOREMOVE)
    mine = _GetCurrentThreadId()
    front = _GetForegroundWindow()
    theirs = _GetWindowThreadProcessId(front, None) if front else 0
    attached = bool(theirs and theirs != mine and _AttachThreadInput(mine, theirs, True))
    try:
        _BringWindowToTop(target.hwnd)
        _SetForegroundWindow(target.hwnd)
    finally:
        if attached:
            _AttachThreadInput(mine, theirs, False)
    return _wait_for(lambda: _foreground() == target.hwnd, timeout=0.6)


def close(window: Window) -> bool:
    """Ask the window to close, like its X button. True when it closed within two seconds."""
    target = _target(window)
    if not _PostMessageW(target.hwnd, _WM_CLOSE, 0, 0):
        raise DesktopUnavailable("Windows no aceptó cerrar la ventana.")
    return _wait_for(lambda: not _IsWindow(target.hwnd) or not _IsWindowVisible(target.hwnd), timeout=2.0)


def press_media_key(key: str, presses: int = 1) -> int:
    """Send ``presses`` down/up pairs of one media key. Returns how many Windows accepted."""
    _require()
    code = MEDIA_KEYS[key]
    presses = max(1, min(int(presses), 10))
    sent = 0
    for _ in range(presses):
        events = (_INPUT * 2)()
        for index, flags in enumerate((_KEYEVENTF_EXTENDEDKEY, _KEYEVENTF_EXTENDEDKEY | _KEYEVENTF_KEYUP)):
            events[index].type = _INPUT_KEYBOARD
            events[index].u.ki = _KEYBDINPUT(wVk=code, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
        accepted = _SendInput(2, events, ctypes.sizeof(_INPUT))
        if accepted != 2:
            break
        sent += 1
        if presses > 1:
            time.sleep(0.04)
    if not sent:
        raise DesktopUnavailable("Windows no aceptó la tecla multimedia.")
    return sent


def match_windows(windows: Iterable[Window], *, window_id: str = "", app: str = "",
                  title: str = "") -> list[Window]:
    """The windows that match what the model named: an id from a list, or app and/or title.

    ``app`` matches the program name whole (accents and case ignored); ``title`` matches
    any part of the title. Both given: both must match.
    """
    rows = list(windows)
    if window_id:
        return [window for window in rows if window.id == window_id]
    wanted_app, wanted_title = fold(app), fold(title)
    if not wanted_app and not wanted_title:
        return []
    return [window for window in rows
            if (not wanted_app or fold(window.app) == wanted_app)
            and (not wanted_title or wanted_title in fold(window.title))]
