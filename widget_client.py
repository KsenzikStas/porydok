from __future__ import annotations

import calendar
import ctypes
import datetime
import ipaddress
import json
import os
import platform
import queue
import socket
import ssl
import sys
import threading
import time
import traceback
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener

import update_security

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def _validate_server_url(url: str) -> None:
    """Never transmit credentials over insecure LAN HTTP or via userinfo."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        _ = parsed.port  # reject malformed port
        if not host or parsed.username is not None or parsed.password is not None:
            raise ValueError
        if parsed.scheme == "https":
            return
        if parsed.scheme == "http" and ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    raise URLError("Используйте HTTPS для подключения по сети (HTTP разрешён только на 127.0.0.1).")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # urllib otherwise forwards Authorization to redirects; refuse all.
        raise HTTPError(req.full_url, code, "Перенаправление запрещено", headers, fp)


@lru_cache(maxsize=1)
def _secure_opener(ca_path: str):
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if hasattr(context, "hostname_checks_common_name"):
        context.hostname_checks_common_name = False
    if os.path.isfile(ca_path):
        context.load_verify_locations(cafile=ca_path)
    return build_opener(ProxyHandler({}), HTTPSHandler(context=context), _NoRedirect())


def _open_request(req: Request, timeout: int):
    _validate_server_url(req.full_url)
    return _secure_opener(os.path.join(BASE_DIR, "poryadok_ca.pem")).open(req, timeout=timeout)


APP_NAME = "Порядок"
APP_USER_MODEL_ID = "Poryadok.DesktopClient"
CLIENT_VERSION = "7.4.0"


def _client_arch() -> str:
    return "x64" if platform.architecture()[0] == "64bit" else "x86"


def _parse_version(ver: str) -> Tuple[int, ...]:
    nums: List[int] = []
    for part in str(ver or "").strip().split("."):
        if part.isdigit():
            nums.append(int(part))
        else:
            break
    return tuple(nums) if nums else (0,)


def _cleanup_old_exe() -> None:
    if not getattr(sys, "frozen", False):
        return
    # Keep .old as a known prior release for manual rollback if the next boot fails.
    for suffix in (".new",):
        p = sys.executable + suffix
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass

CONFIG_FILE = os.path.join(BASE_DIR, "widget_config.json")
CACHE_FILE = os.path.join(BASE_DIR, "tasks_cache.json")
ICON_FILE = os.path.join(BASE_DIR, "widget.ico")
if not os.path.exists(ICON_FILE) and getattr(sys, "_MEIPASS", None):
    ICON_FILE = os.path.join(sys._MEIPASS, "widget.ico")
ERROR_LOG_FILE = os.path.join(BASE_DIR, "client_error.log")


def setup_windows_app_identity() -> None:
    """Устанавливает AppUserModelID процесса для корректной группировки в панели задач (без записи в реестр)."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def show_fatal_error(title: str, details: str):
    """Записывает ошибку в client_error.log и показывает нативное окно Windows."""
    try:
        with open(ERROR_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n=== {datetime.datetime.now().isoformat()} ===\n{details}\n")
    except OSError:
        pass
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(
                None,
                f"{details}\n\nПодробности также сохранены в:\n{ERROR_LOG_FILE}",
                title,
                0x10,  # MB_ICONERROR
            )
        except Exception:
            pass
    else:
        sys.stderr.write(details + "\n")


try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except Exception:
    show_fatal_error("Ошибка запуска клиента (Tkinter)", traceback.format_exc())
    sys.exit(1)


MONTHS_RU = (
    "", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
)
DAYS_SHORT_RU = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

TAG_STYLES = {
    "Без тега": ("", ""),
    "Важно!": ("#FFE066", "#5C4700"),
    "Внимание!": ("#52B788", "#FFFFFF"),
    "Очень срочно!!!": ("#E63946", "#FFFFFF"),
}

DEFAULT_CONFIG = {
    "server_url": "http://127.0.0.1:8000",
    "session_token": "",
    "user_login": "",
    "user_full_name": "",
    "user_role": "employee",
    "remember_login": True,
    "only_mine": True,
    "opacity": 95,
    "pin_mode": 0,
    "theme": "light",
    "density": "comfortable",
    "notifications_enabled": True,
    "notification_sound": True,
}


def safe_tk_text(text: Any) -> str:
    """Удаляет 4-байтовые символы (> U+FFFF), которые не поддерживает Tcl/Tk 8.6."""
    s = str(text) if text is not None else ""
    return "".join(ch for ch in s if ord(ch) <= 0xFFFF)

FONT_MAIN = ("Segoe UI", 12)
FONT_BOLD = ("Segoe UI", 12, "bold")
FONT_SMALL = ("Segoe UI", 10)
FONT_SMALL_BOLD = ("Segoe UI", 10, "bold")
FONT_HEADER = ("Segoe UI", 13, "bold")


def load_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8-sig") as f:
                stored = json.load(f)
                if isinstance(stored, dict):
                    cfg.update(stored)
        except (OSError, UnicodeError, json.JSONDecodeError):
            pass
    # Old versions persisted raw session credentials. Force a fresh login and
    # scrub the legacy file immediately without changing the saved preferences.
    legacy_secret = cfg.get("session_token") or cfg.get("api_token")
    cfg["session_token"] = ""
    cfg.pop("api_token", None)
    if legacy_secret:
        save_config(cfg)
    return cfg


def save_config(cfg: Dict[str, Any]):
    tmp_path = CONFIG_FILE + ".tmp"
    try:
        to_save = dict(cfg)
        # Session tokens are process-memory only on every platform.
        to_save.pop("session_token", None)
        to_save.pop("api_token", None)
        if not to_save.get("remember_login", True):
            to_save["user_login"] = ""
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(to_save, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, CONFIG_FILE)
    except (OSError, TypeError, ValueError):
        try:
            os.remove(tmp_path)
        except OSError:
            pass


def load_cache() -> List[Dict[str, Any]]:
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except (OSError, UnicodeError, json.JSONDecodeError):
            pass
    return []


_CACHE_STATE_LOCK = threading.Lock()
_CACHE_IO_LOCK = threading.Lock()
_CACHE_GEN = 0
_CACHE_PENDING: Optional[Tuple[int, str]] = None
_CACHE_WAKE = threading.Event()
_CACHE_WORKER_STARTED = False


def get_cache_session_generation() -> int:
    with _CACHE_STATE_LOCK:
        return _CACHE_GEN


def bump_cache_session_generation() -> int:
    """Stage 6.5: Invalidate any pending background cache writes from a previous user/server session."""
    global _CACHE_GEN, _CACHE_PENDING
    with _CACHE_STATE_LOCK:
        _CACHE_GEN += 1
        _CACHE_PENDING = None
        return _CACHE_GEN


def _write_cache_snapshot_if_current(expected_gen: int, payload_json: str) -> bool:
    tmp_path = CACHE_FILE + ".tmp"
    with _CACHE_IO_LOCK:
        with _CACHE_STATE_LOCK:
            if expected_gen != _CACHE_GEN:
                return False
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(payload_json)
            with _CACHE_STATE_LOCK:
                if expected_gen != _CACHE_GEN:
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                    return False
                os.replace(tmp_path, CACHE_FILE)
            return True
        except OSError:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            return False


def _cache_worker_loop() -> None:
    global _CACHE_PENDING
    while True:
        _CACHE_WAKE.wait()
        while True:
            with _CACHE_STATE_LOCK:
                item = _CACHE_PENDING
                _CACHE_PENDING = None
                if item is None:
                    _CACHE_WAKE.clear()
                    break
            gen, payload_json = item
            _write_cache_snapshot_if_current(gen, payload_json)


def _ensure_cache_worker() -> None:
    global _CACHE_WORKER_STARTED
    with _CACHE_STATE_LOCK:
        if not _CACHE_WORKER_STARTED:
            _CACHE_WORKER_STARTED = True
            threading.Thread(target=_cache_worker_loop, daemon=True).start()


def save_cache(tasks: List[Dict[str, Any]], expected_gen: Optional[int] = None) -> bool:
    payload_json = json.dumps(list(tasks), ensure_ascii=False)
    gen = get_cache_session_generation() if expected_gen is None else int(expected_gen)
    return _write_cache_snapshot_if_current(gen, payload_json)


def save_cache_async(tasks: List[Dict[str, Any]], expected_gen: Optional[int] = None) -> None:
    """Stage 6.5: Single-worker coalesced atomic cache writer guarded by session generation."""
    global _CACHE_PENDING
    payload_json = json.dumps(list(tasks), ensure_ascii=False)
    _ensure_cache_worker()
    with _CACHE_STATE_LOCK:
        gen = _CACHE_GEN if expected_gen is None else int(expected_gen)
        if gen != _CACHE_GEN:
            return
        _CACHE_PENDING = (gen, payload_json)
        _CACHE_WAKE.set()


# =========================================================================
#  Нативный системный трей Windows 10/11 на стандартном ctypes
# =========================================================================
class WindowsTrayIcon:
    WM_USER_TRAY = 0x0400 + 20
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_COMMAND = 0x0111
    WM_DESTROY = 0x0002

    NIM_ADD = 0x00000000
    NIM_MODIFY = 0x00000001
    NIM_DELETE = 0x00000002

    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004
    NIF_INFO = 0x00000010
    NIIF_INFO = 0x00000001
    NIIF_USER = 0x00000004
    NIIF_LARGE_ICON = 0x00000020

    TPM_LEFTALIGN = 0x0000
    TPM_BOTTOMALIGN = 0x0020
    TPM_RIGHTBUTTON = 0x0002

    ID_SHOW = 1001
    ID_WORD = 1002
    ID_CFG = 1003
    ID_QUIT = 1004

    def __init__(self, tooltip: str, on_toggle, on_word, on_settings, on_quit):
        self.tooltip = tooltip
        self.on_toggle = on_toggle
        self.on_word = on_word
        self.on_settings = on_settings
        self.on_quit = on_quit
        self._hwnd = None
        self._hicon = None
        self._running = False
        self.ready = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._wndproc_ref = None

    def start(self):
        if sys.platform != "win32":
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_win32_loop_safe, daemon=True)
        self._thread.start()

    def _run_win32_loop_safe(self):
        try:
            self._run_win32_loop()
        except Exception:
            self.ready.clear()
            try:
                with open(ERROR_LOG_FILE, "a", encoding="utf-8") as f:
                    f.write(f"\n=== Tray warning {datetime.datetime.now().isoformat()} ===\n{traceback.format_exc()}\n")
            except OSError:
                pass

    def _run_win32_loop(self):
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        kernel32 = ctypes.windll.kernel32

        WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t
        )

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
            ]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uTimeoutOrVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16),
                ("hBalloonIcon", wintypes.HICON),
            ]

        self._NOTIFYICONDATAW = NOTIFYICONDATAW
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.LoadIconW.restype = wintypes.HICON
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
            wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
        restart = user32.RegisterWindowMessageW("TaskbarCreated")

        def register_icon():
            self.ready.clear()
            if shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid)):
                self.ready.set()
            else:
                self.on_toggle()

        def show_context_menu(hwnd):
            hmenu = user32.CreatePopupMenu()
            user32.AppendMenuW(hmenu, 0x0000, self.ID_SHOW, "Показать виджет")
            user32.AppendMenuW(hmenu, 0x0000, self.ID_WORD, "Загрузить Word (.docx)")
            user32.AppendMenuW(hmenu, 0x0000, self.ID_CFG, "Логин / Сервер")
            user32.AppendMenuW(hmenu, 0x0800, 0, None)
            user32.AppendMenuW(hmenu, 0x0000, self.ID_QUIT, "Выход")
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            user32.TrackPopupMenu(
                hmenu,
                self.TPM_LEFTALIGN | self.TPM_BOTTOMALIGN | self.TPM_RIGHTBUTTON,
                pt.x,
                pt.y,
                0,
                hwnd,
                None,
            )
            user32.DestroyMenu(hmenu)

        def wndproc(hwnd, msg, wparam, lparam):
            if restart and msg == restart and self._hwnd:
                register_icon()
                return 0
            if msg == self.WM_USER_TRAY:
                ev = lparam & 0xFFFF
                if ev in (self.WM_LBUTTONUP, self.WM_LBUTTONDBLCLK):
                    self.on_toggle()
                elif ev == self.WM_RBUTTONUP:
                    show_context_menu(hwnd)
                return 0
            if msg == self.WM_COMMAND:
                cmd = wparam & 0xFFFF
                if cmd == self.ID_SHOW:
                    self.on_toggle()
                elif cmd == self.ID_WORD:
                    self.on_word()
                elif cmd == self.ID_CFG:
                    self.on_settings()
                elif cmd == self.ID_QUIT:
                    self.on_quit()
                return 0
            if msg == self.WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"TaskWidgetTrayClass_{os.getpid()}"

        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        if not user32.RegisterClassW(ctypes.byref(wc)):
            raise ctypes.WinError()

        hwnd = user32.CreateWindowExW(0, cls_name, APP_NAME, 0, 0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            raise ctypes.WinError()

        hicon = None
        hballoon = None
        if os.path.exists(ICON_FILE):
            sm_cx = user32.GetSystemMetrics(49) or 16
            sm_cy = user32.GetSystemMetrics(50) or 16
            hicon = user32.LoadImageW(None, ICON_FILE, 1, sm_cx, sm_cy, 0x0010)
            hballoon = user32.LoadImageW(None, ICON_FILE, 1, 64, 64, 0x0010)
        if not hicon:
            hicon = user32.LoadIconW(None, ctypes.c_void_p(32512))
        self._hicon = hicon
        self._hballoon_icon = hballoon or hicon

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
        nid.uCallbackMessage = self.WM_USER_TRAY
        nid.hIcon = hicon
        nid.szTip = self.tooltip[:127]
        self._hwnd = hwnd
        register_icon()

        msg = wintypes.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self.ready.clear()
        shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(nid))
        user32.DestroyWindow(hwnd)

    def notify(self, title: str, text: str):
        if sys.platform != "win32" or not self._hwnd or not hasattr(self, "_NOTIFYICONDATAW"):
            return
        try:
            shell32 = ctypes.windll.shell32
            nid = self._NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(self._NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            nid.uFlags = self.NIF_INFO
            nid.szInfoTitle = title[:63]
            nid.szInfo = text[:255]
            balloon_ic = getattr(self, "_hballoon_icon", None) or getattr(self, "_hicon", None)
            if balloon_ic:
                nid.dwInfoFlags = self.NIIF_USER | self.NIIF_LARGE_ICON
                nid.hBalloonIcon = balloon_ic
            else:
                nid.dwInfoFlags = self.NIIF_INFO
            shell32.Shell_NotifyIconW(self.NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            pass

    def stop(self):
        self._running = False
        if sys.platform == "win32" and self._hwnd:
            try:
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
                user32.PostMessageW(self._hwnd, 0x0010, 0, 0)
            except Exception:
                pass


# =========================================================================
#  Вспомогательные функции Win32 (64-bit safe HWND)
# =========================================================================
def _get_top_hwnd(root: tk.Tk):
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    wid = root.winfo_id()
    return user32.GetParent(wid) or wid


def enable_windows_dpi_awareness():
    """Включает нативную поддержку High-DPI на Windows (убирает мыльное масштабирование текста и иконок)."""
    if sys.platform != "win32":
        return
    try:
        # Per-Monitor DPI Aware v2 (Win10 1703+)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _dpi_scale(root: Optional[tk.Misc] = None) -> float:
    if root is None:
        return 1.0
    try:
        if sys.platform == "win32":
            try:
                get_dpi = ctypes.windll.user32.GetDpiForWindow
                get_dpi.argtypes = [ctypes.c_void_p]
                get_dpi.restype = ctypes.c_uint
                dpi = get_dpi(root.winfo_id())
                if dpi:
                    return max(1.0, min(2.5, dpi / 96.0))
            except (AttributeError, OSError):
                pass
        dpi = float(root.winfo_fpixels("1i"))
        if dpi >= 96.0:
            return max(1.0, min(2.5, dpi / 96.0))
    except Exception:
        pass
    return 1.0


# Tk 8.6 keeps the scale of the screen it started on. The names below are exactly how Tkinter spells
# font=("Segoe UI", 12, "bold"), and Tk looks a font up by name first, so every such font follows its screen.
_FONT_NAMES = {
    "{Segoe UI} %d%s" % (size, " bold" if bold else ""): (size, "bold" if bold else "normal")
    for size in (8, 9, 10, 11, 12, 13, 14, 16, 18) for bold in (False, True)
}
_SYSTEM_FONTS = ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont")


def _font_px(size: int, scale: float) -> int:
    return -round(size * scale * 96 / 72)  # Negative means pixels in Tk.


def set_font_scale(root, scale: float):
    """Sizes all fonts of the application for a screen; existing widgets redraw themselves."""
    call = root.tk.call
    known = set(root.tk.splitlist(call("font", "names")))
    for name, (size, weight) in _FONT_NAMES.items():
        call("font", "configure" if name in known else "create", name,
             "-family", "Segoe UI", "-size", _font_px(size, scale), "-weight", weight)
    if not hasattr(root, "_system_fonts"):
        start = float(call("tk", "scaling"))  # Pixels per point.
        root._system_fonts = {}
        for name in _SYSTEM_FONTS:
            size = int(call("font", "configure", name, "-size"))
            root._system_fonts[name] = abs(size) if size < 0 else size * start
        root._system_scale = start * 72 / 96
    for name, px in root._system_fonts.items():
        call("font", "configure", name, "-size", -round(px * scale / root._system_scale))
    root._font_scale = scale


def scale_dialog(win, scale: float):
    """Fits one dialog to its screen when that differs from the screen of the main window."""
    own = abs(scale - win._root()._font_scale) > .01

    def visit(w):
        try:
            name = str(w.cget("font"))
        except tk.TclError:
            name = ""
        if name not in _FONT_NAMES:
            name = getattr(w, "_font_name", "")
        if name:
            w._font_name = name
            size, weight = _FONT_NAMES[name]
            w.configure(font=("Segoe UI", _font_px(size, scale), weight) if own else name)
        for child in w.winfo_children():
            if not isinstance(child, tk.Toplevel):
                visit(child)
    visit(win)
    if hasattr(win, "_fixed_size"):
        _lock_size(win)


def _mouse_down() -> bool:
    return sys.platform == "win32" and any(ctypes.windll.user32.GetAsyncKeyState(key) & 0x8000 for key in (1, 2))


def follow_dpi(win):
    """Rescales a window as soon as it gets to a screen with another scale."""
    if not win.winfo_exists() or not hasattr(win._root(), "_font_scale"):
        return
    scale = _dpi_scale(win)
    if abs(scale - getattr(win, "_dpi", win._root()._font_scale)) <= .01:
        return
    # The new size can move the window back over the border; at most one change a second keeps it from flickering.
    wait = getattr(win, "_dpi_at", 0) + 1 - time.monotonic()
    if wait > 0:
        if not getattr(win, "_dpi_job", None):
            def later():
                win._dpi_job = None
                follow_dpi(win)
            win._dpi_job = win.after(int(wait * 1000) + 1, later)
        return
    win._dpi, win._dpi_at = scale, time.monotonic()
    (getattr(win, "_on_dpi", None) or (lambda value: scale_dialog(win, value)))(scale)


def track_dpi(root):
    def configured(event):
        if isinstance(event.widget, (tk.Tk, tk.Toplevel)) and not event.widget.wm_overrideredirect():
            follow_dpi(event.widget)

    def mapped(event):
        if hasattr(event.widget, "_fixed_size"):
            _maximize_box(event.widget, False)
            _lock_size(event.widget)
    for name in ("Tk", "Toplevel"):
        root.bind_class(name, "<Configure>", configured)
        root.bind_class(name, "<Map>", mapped)


def fixed_size(win, size: str = ""):
    """Use instead of resizable(False, False): with that, Tk 8.6 adds the difference between the frames
    of two screens to the window on every move, and a dragged window grows. Equal limits do not grow."""
    win._fixed_size = size
    win._free_size = win.maxsize()
    if size:
        win.geometry(size)


def free_size(win):
    if hasattr(win, "_fixed_size"):
        del win._fixed_size
        win.minsize(1, 1)
        win.maxsize(*win._free_size)
        _maximize_box(win, True)


def _lock_size(win):
    win.update_idletasks()
    if win._fixed_size:
        w, h = map(int, win._fixed_size.split("x"))
    else:
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    win.minsize(w, h)
    win.maxsize(w, h)
    win.geometry(f"{w}x{h}")


def _maximize_box(win, on: bool):
    if sys.platform != "win32":
        return
    user32, hwnd = ctypes.windll.user32, ctypes.c_void_p(_get_top_hwnd(win))
    style = user32.GetWindowLongW(hwnd, -16)  # GWL_STYLE; 0x10000 is WS_MAXIMIZEBOX
    user32.SetWindowLongW(hwnd, -16, style | 0x10000 if on else style & ~0x10000)


def apply_win_window_icon(root: tk.Tk, ico_path: str):
    """Задаёт нативные ICON_BIG (панель задач) и ICON_SMALL (заголовок) в точном DPI-размере."""
    if sys.platform != "win32" or not ico_path or not os.path.exists(ico_path):
        return
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW.restype = ctypes.c_ssize_t
        hwnd = _get_top_hwnd(root)
        if not hwnd:
            return
        cx_big = user32.GetSystemMetrics(11) or 32   # SM_CXICON
        cy_big = user32.GetSystemMetrics(12) or 32   # SM_CYICON
        cx_sm = user32.GetSystemMetrics(49) or 16    # SM_CXSMICON
        cy_sm = user32.GetSystemMetrics(50) or 16    # SM_CYSMICON
        h_big = user32.LoadImageW(None, os.path.abspath(ico_path), 1, cx_big, cy_big, 0x0010)
        h_sm = user32.LoadImageW(None, os.path.abspath(ico_path), 1, cx_sm, cy_sm, 0x0010)
        if h_big:
            user32.SendMessageW(hwnd, 0x0080, 1, h_big)  # WM_SETICON, ICON_BIG
        if h_sm:
            user32.SendMessageW(hwnd, 0x0080, 0, h_sm)   # WM_SETICON, ICON_SMALL
        root._win_hicons = (h_big, h_sm)
    except Exception:
        pass


def apply_win11_round_corners(root: tk.Tk):
    if sys.platform != "win32":
        return
    try:
        from ctypes import wintypes
        hwnd = _get_top_hwnd(root)
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        preference = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(preference), ctypes.sizeof(preference))
    except Exception:
        pass


def apply_win11_dark_titlebar(root: tk.Tk, dark: bool):
    if sys.platform != "win32":
        return
    try:
        from ctypes import wintypes
        root.update_idletasks()
        hwnd = _get_top_hwnd(root)
        if not hwnd:
            return
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        val = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE: 20 (Win10 2004+ / Win11), 19 (Win10 1809–1909)
        if dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val)) != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
        # Win11 explicit caption & text color (DWMWA_CAPTION_COLOR=35, DWMWA_TEXT_COLOR=36; COLORREF=0x00BBGGRR)
        cap_color = ctypes.c_uint32(0x001D130E if dark else 0xFFFFFFFF)  # #0E131D / default
        txt_color = ctypes.c_uint32(0x00F6F2EE if dark else 0xFFFFFFFF)  # #EEF2F6 / default
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap_color), ctypes.sizeof(cap_color))
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(txt_color), ctypes.sizeof(txt_color))
        # Force Windows 10/11 to immediately repaint the non-client title bar
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
        ]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)  # SWP_NOMOVE|SWP_NOSIZE|SWP_NOZORDER|SWP_FRAMECHANGED
        user32.SendMessageW(hwnd, 0x0086, 0, 0)  # WM_NCACTIVATE inactive
        user32.SendMessageW(hwnd, 0x0086, 1, 0)  # WM_NCACTIVATE active -> repaints dark caption immediately
    except Exception:
        pass


def send_window_to_bottom(root: tk.Tk):
    if sys.platform != "win32":
        return
    try:
        from ctypes import wintypes
        hwnd = _get_top_hwnd(root)
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0013)
    except Exception:
        pass


# =========================================================================
#  Сетевой клиент (100% стандартный urllib + SSE-поток)
# =========================================================================
def http_request(
    method: str,
    url: str,
    headers: Dict[str, str],
    json_body: Optional[Dict[str, Any]] = None,
    raw_body: Optional[bytes] = None,
    timeout: int = 8,
) -> Tuple[int, Any]:
    data = raw_body
    hdrs = dict(headers)
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json; charset=utf-8"

    req = Request(url, data=data, headers=hdrs, method=method)
    try:
        with _open_request(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw else {})
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
        except json.JSONDecodeError:
            detail = {"detail": raw or str(err)}
        return err.code, detail


def http_download(url: str, headers: Dict[str, str], timeout: int = 30) -> Tuple[int, bytes]:
    req = Request(url, headers=dict(headers), method="GET")
    try:
        with _open_request(req, timeout=timeout) as resp:
            return resp.status, resp.read(update_security.MAX_EXE_BYTES + 1)
    except HTTPError as err:
        return err.code, err.read(4096)


def http_download_to_file(
    url: str,
    headers: Dict[str, str],
    save_path: str,
    timeout: int = 60,
) -> Tuple[Optional[int], str]:
    """Stage 4.4: Stream HTTP response in 64 KB chunks to save_path + '.part' on the target volume,
    verify Content-Length, and atomically replace save_path only after full verified transfer.
    Never overwrites an existing file on network interruption, locked destination, or disk error."""
    req = Request(url, headers=dict(headers), method="GET")
    part_path = save_path + ".part"
    try:
        with _open_request(req, timeout=timeout) as resp:
            status = int(resp.status)
            if status != 200:
                raw = resp.read().decode("utf-8", errors="replace")
                return status, raw or f"Код ответа сервера: {status}"
            cl_hdr = resp.headers.get("Content-Length")
            expected_len = int(cl_hdr) if (cl_hdr and cl_hdr.strip().isdigit()) else None
            total_read = 0
            with open(part_path, "wb") as out_f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    total_read += len(chunk)
            if expected_len is not None and total_read != expected_len:
                raise IOError(f"Обрыв передачи файла: получено {total_read} из {expected_len} байт")
            os.replace(part_path, save_path)
            return 200, ""
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
            msg = str(parsed.get("detail") or raw) if isinstance(parsed, dict) else raw
        except json.JSONDecodeError:
            msg = raw or str(err)
        return err.code, msg
    except Exception as exc:
        return None, str(exc)
    finally:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass


def _fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} Б"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} КБ"
    return f"{n / (1024 * 1024):.1f} МБ"


def reconstruct_sse_tasks(previous: Optional[List[Dict[str, Any]]], payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    if payload.get("type") != "delta":
        tasks = payload.get("tasks")
        if not isinstance(tasks, list):
            raise ValueError("Missing SSE snapshot")
        return tasks
    if previous is None:
        raise ValueError("SSE delta without snapshot")
    tasks = {task["id"]: task for task in previous}
    for key in payload["removed"]:
        if key not in tasks:
            raise ValueError("Unknown SSE deletion")
        del tasks[key]
    for task in payload["changed"]:
        tasks[task["id"]] = task
    order = payload.get("order", list(tasks))
    if len(order) != len(tasks) or set(order) != set(tasks):
        raise ValueError("Invalid SSE ordering")
    if payload.get("total_visible", len(tasks)) != len(tasks):
        raise ValueError("Invalid SSE task count")
    return [tasks[key] for key in order]


SESSION_EXPIRED_TEXT = "Сессия истекла — войдите снова"


class SSEWorker(threading.Thread):
    """Фоновый поток для мгновенного получения задач и вопросов по SSE."""
    def __init__(self, server_url: str, session_token: str, user_login: str, only_mine: bool, out_queue: queue.Queue):
        super().__init__(daemon=True)
        self.server_url = server_url.rstrip("/")
        self.session_token = session_token
        self.user_login = user_login
        self.only_mine = only_mine
        self.out_queue = out_queue
        self._stop_event = threading.Event()
        self._active_resp = None

    def stop(self):
        self._stop_event.set()
        # Closing a response during a blocking read can stall Tk until the next ping.
        resp = self._active_resp
        if resp is not None:
            threading.Thread(target=resp.close, daemon=True).start()

    def run(self):
        query = urlencode({
            "only_mine": "true" if self.only_mine else "false",
            "delta": "1",
        })
        url = f"{self.server_url}/api/events?{query}"

        while not self._stop_event.is_set():
            try:
                req = Request(
                    url,
                    headers={
                        "Accept": "text/event-stream",
                        "Authorization": f"Bearer {self.session_token}",
                    },
                )
                with _open_request(req, timeout=30) as resp:
                    self._active_resp = resp
                    snapshot = None
                    self.out_queue.put(("status", True, f"Онлайн: {self.user_login}"))
                    for raw_line in resp:
                        if self._stop_event.is_set():
                            break
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if line.startswith("data:"):
                            payload_str = line[5:].strip()
                            try:
                                payload = json.loads(payload_str)
                                snapshot = reconstruct_sse_tasks(snapshot, payload)
                                # Widgets use copy-on-write for local edits. Keep the list private.
                                payload["tasks"] = list(snapshot)
                                payload["type"] = "sync"
                                self.out_queue.put(("sync", payload))
                            except (ValueError, KeyError, TypeError, AttributeError):
                                # Reconnect to obtain a new authoritative full snapshot.
                                break
                if not self._stop_event.is_set():
                    self.out_queue.put(("status", False, "Связь прервана — переподключение..."))
            except HTTPError as err:
                if err.code == 401:
                    self.out_queue.put(("status", False, SESSION_EXPIRED_TEXT))
                    break  # Only a new login can replace the invalid token.
                else:
                    self.out_queue.put(("status", False, f"Ошибка доступа ({err.code})"))
            except (URLError, OSError, TimeoutError, socket.timeout):
                if not self._stop_event.is_set():
                    self.out_queue.put(("status", False, "Нет связи с сервером..."))
            finally:
                self._active_resp = None

            self._stop_event.wait(3.0)


# =========================================================================
#  Прокручиваемый контейнер для Tkinter
# =========================================================================
class ScrollableFrame(tk.Frame):
    def __init__(self, parent, bg="#FFFFFF"):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)

        self.inner.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self._win_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self._win_id, width=e.width),
        )
        def sync_scroll(first,last):
            self.scrollbar.set(first,last)
            if float(first)<=0 and float(last)>=1:
                self.scrollbar.pack_forget()
            elif not self.scrollbar.winfo_manager():
                self.scrollbar.pack(side="right",fill="y",before=self.canvas)
        self.canvas.configure(yscrollcommand=sync_scroll)

        self.canvas.pack(side="left", fill="both", expand=True)

        self.canvas.bind("<Enter>", lambda _e: self._bind_wheel())
        self.canvas.bind("<Leave>", lambda _e: self._unbind_wheel())

    def _on_wheel(self, event):
        delta = -1 * int(event.delta / 120) if event.delta else 0
        if delta:
            self.canvas.yview_scroll(delta, "units")

    def _bind_wheel(self):
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self):
        self.canvas.unbind_all("<MouseWheel>")

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()


# =========================================================================
#  Форма входа и настроек (работает и как самостоятельное окно, и как диалог)
# =========================================================================
def _populate_login_form(win: tk.Misc, cfg: Dict[str, Any], on_done):
    p = THEMES[resolved_theme(cfg)]
    surf, alt, ink, muted = p["surface"], p["surface_alt"], p["ink"], p["muted"]
    accent = system_color(cfg)
    win.configure(bg=surf)
    apply_win11_dark_titlebar(win, p is THEMES["dark"])
    configure_ttk_theme(win, p, accent)
    if os.path.exists(ICON_FILE):
        try:
            win.iconbitmap(ICON_FILE)
        except Exception:
            pass

    wrap = tk.Frame(win, bg=surf, padx=18, pady=16)
    wrap.pack(fill="both", expand=True)

    tk.Label(wrap, text=f"  {APP_NAME}", bg=accent, fg=contrast(accent),
             anchor="w", padx=8, pady=14, font=FONT_HEADER).grid(
                 row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
    login_var = tk.StringVar(value=cfg.get("user_login", ""))
    password_var = tk.StringVar(value="")
    url_var = tk.StringVar(value=cfg.get("server_url", "http://127.0.0.1:8000"))
    remember_var = tk.BooleanVar(value=bool(cfg.get("remember_login", True)))

    rows = [
        ("Логин:", login_var, ""),
        ("Пароль:", password_var, "*"),
        ("Адрес сервера:", url_var, ""),
    ]
    entries = []
    for idx, (label, var, show) in enumerate(rows, start=1):
        tk.Label(wrap, text=label, bg=surf, fg=ink, font=FONT_MAIN).grid(
            row=idx, column=0, sticky="w", pady=6, padx=(0, 10)
        )
        e = tk.Entry(wrap, textvariable=var, font=FONT_MAIN, width=26, show=show, relief="flat", bd=0, bg=alt, fg=ink)
        e.grid(row=idx, column=1, sticky="ew", pady=6, ipady=5)
        entries.append(e)

    tk.Checkbutton(
        wrap,
        text="Запомнить имя пользователя (не пароль)",
        variable=remember_var,
        bg=surf, fg=muted, font=FONT_SMALL, activebackground=surf,
    ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 12))

    submit_default_txt = "Сохранить" if isinstance(win, tk.Toplevel) else "Открыть задачи"
    state = {"busy": False, "cancelled": False, "after_id": None}
    login_q: queue.Queue = queue.Queue()

    btn_row = tk.Frame(wrap, bg=surf)
    btn_row.grid(row=5, column=0, columnspan=2, sticky="e")

    def on_cancel():
        state["cancelled"] = True
        aid = state.get("after_id")
        if aid is not None:
            try:
                win.after_cancel(aid)
            except Exception:
                pass
            state["after_id"] = None
        try:
            win.destroy()
        except Exception:
            pass

    cancel_btn = tk.Button(
        btn_row, text="Отмена", font=FONT_MAIN, bg=p["hover"], fg=ink,
        relief="flat", padx=14, pady=5, command=on_cancel, cursor="hand2",
    )
    cancel_btn.pack(side="right", padx=(8, 0))
    submit_btn = tk.Button(
        btn_row, text=submit_default_txt,
        font=FONT_BOLD, bg=accent, fg=contrast(accent),
        relief="flat", padx=16, pady=5, cursor="hand2",
    )
    submit_btn.pack(side="right")

    def set_inputs_busy(busy: bool):
        state["busy"] = busy
        if not win.winfo_exists():
            return
        submit_btn.configure(
            state="disabled" if busy else "normal",
            text="Вход…" if busy else submit_default_txt,
        )
        for ent in entries:
            if ent.winfo_exists():
                ent.configure(state="disabled" if busy else "normal")

    def do_save():
        if state["busy"] or state["cancelled"] or not win.winfo_exists():
            return
        login = login_var.get().strip()
        password = password_var.get()
        url = url_var.get().strip().rstrip("/")
        remember = bool(remember_var.get())
        if not login:
            messagebox.showwarning("Логин", "Укажите ваш логин.", parent=win)
            return
        if not password:
            messagebox.showwarning("Пароль", "Введите пароль учётной записи.", parent=win)
            return
        if not url:
            messagebox.showwarning("Сервер", "Укажите адрес сервера (например https://192.168.1.50:8000).", parent=win)
            return
        try:
            _validate_server_url(url)
        except URLError as exc:
            messagebox.showwarning("Сервер", str(exc.reason), parent=win)
            return

        set_inputs_busy(True)

        def worker():
            try:
                sc, resp_data = http_request(
                    "POST",
                    f"{url}/api/login",
                    {},
                    json_body={"login": login, "password": password, "remember": False},
                    timeout=8,
                )
                login_q.put(("ok", sc, resp_data))
            except Exception as exc:
                login_q.put(("err", None, str(exc)))

        def poll_result():
            state["after_id"] = None
            if state["cancelled"] or not win.winfo_exists():
                return
            try:
                kind, status_code, data = login_q.get_nowait()
            except queue.Empty:
                state["after_id"] = win.after(25, poll_result)
                return

            if state["cancelled"] or not win.winfo_exists():
                return
            set_inputs_busy(False)
            if kind == "err":
                messagebox.showwarning("Нет связи с сервером", safe_tk_text(str(data)), parent=win)
                return
            if status_code != 200 or not isinstance(data, dict) or not data.get("token"):
                detail = data.get("detail", "Ошибка входа") if isinstance(data, dict) else str(data)
                messagebox.showwarning("Ошибка входа", safe_tk_text(str(detail)), parent=win)
                return
            user_info = data.get("user") or {}
            on_done({
                "user_login": user_info.get("login", login),
                "user_full_name": user_info.get("full_name", login),
                "user_role": user_info.get("role", "employee"),
                "server_url": url,
                "session_token": data["token"],
                "remember_login": remember,
            })
            if isinstance(win, tk.Toplevel) and win.winfo_exists():
                win.destroy()

        threading.Thread(target=worker, daemon=True).start()
        state["after_id"] = win.after(25, poll_result)

    theme_controls(win, p, accent)
    submit_btn.configure(command=do_save)
    win.protocol("WM_DELETE_WINDOW", on_cancel)
    win.bind("<Return>", lambda _e: do_save())
    win.update_idletasks()
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    w, h = win.winfo_width(), win.winfo_height()
    win.geometry(f"+{(sw - w) // 2}+{(sh - h) // 2}")
    win.deiconify()
    win.lift()
    win.focus_force()
    entries[0].focus_set()


def watch_activation(win, event, show):
    if event is None or getattr(win, "_poryadok_activation_watched", False):
        return
    win._poryadok_activation_watched = True
    def check():
        if ctypes.windll.kernel32.WaitForSingleObject(ctypes.c_void_p(event), 0) == 0:
            show()
        win.after(150, check)
    check()


class LoginSettingsDialog(tk.Toplevel):
    def __init__(self, parent, cfg: Dict[str, Any]):
        super().__init__(parent)
        self.result: Optional[Dict[str, Any]] = None
        self.title("Настройки подключения")
        fixed_size(self)
        self.attributes("-topmost", True)
        self.grab_set()
        _populate_login_form(self, cfg, lambda res: setattr(self, "result", res))


class AddTaskDialog(tk.Toplevel):
    def __init__(
        self,
        parent,
        default_date: datetime.date,
        default_assignee: str,
        projects: List[str],
        users: Optional[List[Dict[str, Any]]] = None,
        departments: Optional[List[Dict[str, Any]]] = None,
        user_role: str = "employee",
        user_department_id: Optional[int] = None,
        is_manager: bool = False,
        theme: str = "light",
        accent: str = "#2563EB",
        accent_ink: str = "#FFFFFF",
    ):
        super().__init__(parent)
        p = THEMES.get(theme, THEMES["light"])
        surf, alt, hov, brd, ink, muted = p["surface"], p["surface_alt"], p["hover"], p["border"], p["ink"], p["muted"]
        self.result: Optional[Dict[str, Any]] = None
        self._users = users or []
        self._departments = departments or []
        self._shared_by_label: Dict[str, Dict[str, Any]] = {}
        if is_manager:
            if user_role in ("unit_head", "admin"):
                self._shared_by_label["Всем (всё подразделение)"] = {"shared_scope": "unit", "department_id": None}
                for d in self._departments:
                    dname = str(d.get("name") or "").strip()
                    if dname and d.get("id") is not None:
                        self._shared_by_label[f"Отдел: {dname}"] = {"shared_scope": "department", "department_id": int(d["id"])}
            elif user_role == "dept_head" and user_department_id is not None:
                my_dept = next((d for d in self._departments if d.get("id") == user_department_id), None)
                dlabel = f"Отдел: {my_dept['name']}" if my_dept else "Весь мой отдел"
                self._shared_by_label[dlabel] = {"shared_scope": "department", "department_id": int(user_department_id)}
        visible_users = [u for u in self._users if u.get("is_active", True)]
        if user_role == "dept_head" and user_department_id is not None:
            visible_users = [u for u in visible_users if u.get("department_id") == user_department_id]
        self._user_by_label = {
            f"{u.get('full_name', '')} ({u.get('login', '')})": u for u in visible_users
        }
        self.title("Новая задача")
        self.configure(bg=surf)
        fixed_size(self)
        self.attributes("-topmost", True)
        apply_win11_dark_titlebar(self, theme == "dark")
        self.grab_set()

        wrap = tk.Frame(self, bg=surf, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)

        self.title_var = tk.StringVar()
        self.assignee_var = tk.StringVar(value=default_assignee)
        self.date_var = tk.StringVar(value=default_date.strftime("%d.%m.%Y"))
        self.tag_var = tk.StringVar(value="Без тега")
        self.project_var = tk.StringVar(value=(projects[0] if projects else "План работы"))
        self.personal_var = tk.BooleanVar(value=False)

        entry_opts = dict(
            font=FONT_MAIN, width=28, relief="flat", bd=0,
            bg=alt, fg=ink, insertbackground=ink,
            highlightthickness=1, highlightbackground=brd, highlightcolor=accent,
        )
        assignee_user_values = list(self._user_by_label.keys())
        assignee_values = list(self._shared_by_label.keys()) + assignee_user_values
        if assignee_values and is_manager:
            self.assignee_widget: tk.Widget = ttk.Combobox(
                wrap, textvariable=self.assignee_var, values=assignee_values, font=FONT_MAIN, width=26
            )
        else:
            self.assignee_widget = tk.Entry(wrap, textvariable=self.assignee_var, **entry_opts)

        fields = [
            ("Мероприятие:", tk.Entry(wrap, textvariable=self.title_var, **entry_opts)),
            ("Ответственный:", self.assignee_widget),
            ("Срок (ДД.ММ.ГГГГ):", tk.Entry(wrap, textvariable=self.date_var, **entry_opts)),
            ("Тег:", ttk.Combobox(wrap, textvariable=self.tag_var, values=list(TAG_STYLES.keys()), state="readonly", font=FONT_MAIN)),
            ("Группа:", ttk.Combobox(wrap, textvariable=self.project_var, values=projects or ["План работы"], font=FONT_MAIN)),
        ]
        for idx, (lbl, widget) in enumerate(fields):
            tk.Label(wrap, text=lbl, bg=surf, fg=ink, font=FONT_MAIN).grid(
                row=idx, column=0, sticky="w", pady=5, padx=(0, 10)
            )
            widget.grid(row=idx, column=1, sticky="ew", pady=5, ipady=3 if isinstance(widget, tk.Entry) else 0)

        self.co_listbox: Optional[tk.Listbox] = None
        row_idx = len(fields)
        if assignee_user_values and is_manager:
            tk.Label(wrap, text="Соисполнители:", bg=surf, fg=ink, font=FONT_MAIN).grid(
                row=row_idx, column=0, sticky="nw", pady=5, padx=(0, 10)
            )
            self.co_listbox = tk.Listbox(
                wrap, selectmode="multiple", height=3, font=FONT_SMALL, relief="flat", bd=0,
                bg=alt, fg=ink, selectbackground=accent, selectforeground=accent_ink,
                highlightthickness=1, highlightbackground=brd, highlightcolor=accent, exportselection=False,
            )
            for lbl in assignee_user_values:
                self.co_listbox.insert("end", lbl)
            self.co_listbox.grid(row=row_idx, column=1, sticky="ew", pady=5)
            row_idx += 1

        def _toggle_personal():
            st = "disabled" if self.personal_var.get() else "normal"
            self.assignee_widget.configure(state=st)
            if self.co_listbox is not None:
                self.co_listbox.configure(state=st)

        tk.Checkbutton(
            wrap,
            text="Личная задача (вижу только я)",
            variable=self.personal_var,
            command=_toggle_personal,
            bg=surf, fg=muted, selectcolor=surf, font=FONT_SMALL,
            activebackground=surf, activeforeground=ink, cursor="hand2",
        ).grid(row=row_idx, column=0, columnspan=2, sticky="w", pady=(6, 4))

        btn_row = tk.Frame(wrap, bg=surf)
        btn_row.grid(row=row_idx + 1, column=0, columnspan=2, sticky="e", pady=(10, 0))
        tk.Button(
            btn_row, text="Отмена", font=FONT_MAIN, bg=hov, fg=ink,
            activebackground=brd, activeforeground=ink,
            relief="flat", padx=14, pady=5, cursor="hand2", command=self.destroy,
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            btn_row, text="Добавить", font=FONT_BOLD, bg=accent, fg=accent_ink,
            relief="flat", padx=16, pady=5, cursor="hand2", command=self._submit,
        ).pack(side="right")

        configure_ttk_theme(self, p, accent)
        theme_controls(self, p, accent)
        fields[0][1].focus_set()

    def _submit(self):
        title = self.title_var.get().strip()
        if not title:
            messagebox.showwarning("Задача", "Введите название мероприятия.", parent=self)
            return
        raw_d = self.date_var.get().strip()
        try:
            dt = datetime.datetime.strptime(raw_d, "%d.%m.%Y").date()
        except ValueError:
            try:
                dt = datetime.date.fromisoformat(raw_d)
            except ValueError:
                messagebox.showwarning("Дата", "Введите дату в формате ДД.ММ.ГГГГ (например 26.11.2026).", parent=self)
                return

        is_personal = self.personal_var.get()
        raw_assignee = self.assignee_var.get().strip()
        shared_info = None if is_personal else self._shared_by_label.get(raw_assignee)
        selected_u = None if (is_personal or shared_info) else self._user_by_label.get(raw_assignee)
        co_ids: List[int] = []
        if not is_personal and not shared_info and self.co_listbox is not None:
            for idx in self.co_listbox.curselection():
                u_obj = self._user_by_label.get(self.co_listbox.get(idx))
                if u_obj and (selected_u is None or u_obj["id"] != selected_u["id"]):
                    co_ids.append(int(u_obj["id"]))
        self.result = {
            "title": title,
            "assignee": "" if is_personal else (raw_assignee if shared_info else (selected_u["full_name"] if selected_u else raw_assignee)),
            "assignee_id": None if (is_personal or shared_info) else (selected_u["id"] if selected_u else None),
            "coassignee_ids": co_ids,
            "is_personal": is_personal,
            "date": dt.isoformat(),
            "tag": self.tag_var.get(),
            "project": self.project_var.get().strip() or ("Личные" if is_personal else "План работы"),
            "done": False,
            "in_progress": False,
        }
        if shared_info:
            self.result["shared_scope"] = shared_info["shared_scope"]
            if shared_info.get("department_id") is not None:
                self.result["department_id"] = shared_info["department_id"]
        self.destroy()


def _attach_tooltip(widget: tk.Widget, text: str, pal: Dict[str, Any]):
    """Компактная всплывающая подсказка при наведении на иконку-кнопку."""
    tip = {"win": None}

    def show(_e=None):
        if tip["win"] is not None or not widget.winfo_exists():
            return
        themed = getattr(widget, "_poryadok_palette", pal)
        w = tk.Toplevel(widget)
        w.wm_overrideredirect(True)
        try:
            w.attributes("-topmost", True)
        except Exception:
            pass
        x = widget.winfo_rootx() + 4
        y = widget.winfo_rooty() + widget.winfo_height() + 4
        w.wm_geometry(f"+{x}+{y}")
        tk.Label(
            w, text=safe_tk_text(text), bg=themed["surface_alt"], fg=themed["ink"],
            font=("Segoe UI", 8), padx=7, pady=3, relief="solid", bd=1,
        ).pack()
        tip["win"] = w

    def hide(_e=None):
        w = tip["win"]
        tip["win"] = None
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass

    widget.bind("<Enter>", show, add="+")
    widget.bind("<Leave>", hide, add="+")
    widget.bind("<Button-1>", hide, add="+")
    widget.bind("<Destroy>", hide, add="+")


class TaskQuestionsDialog(tk.Toplevel):
    """Окно задачи: действия, вложения (до 5 файлов до 50 МБ), ZIP-архив и обсуждение."""
    MESSAGE_COOLDOWN_SEC = 3.0

    def __init__(
        self,
        parent,
        task: Dict[str, Any],
        current_login: str,
        on_send,
        on_upload=None,
        on_download=None,
        on_delete_att=None,
        on_archive=None,
        on_history=None,
        on_action=None,
        on_reschedule=None,
        on_reject_reschedule=None,
        on_save_ref=None,
        on_submit_ref=None,
        on_reassign=None,
        can_review_fn=None,
        can_reassign_fn=None,
        is_admin: bool = False,
        theme: str = "light",
        accent: str = "#2563EB",
        accent_ink: str = "#FFFFFF",
    ):
        super().__init__(parent)
        self.theme = theme
        self.pal = p = THEMES.get(theme, THEMES["light"])
        self.accent = accent
        self.accent_ink = accent_ink
        surf, alt, hov, brd, ink, muted = p["surface"], p["surface_alt"], p["hover"], p["border"], p["ink"], p["muted"]

        self.task_id = task["id"]
        self.current_login = current_login
        self.on_send = on_send
        self.on_upload = on_upload
        self.on_download = on_download
        self.on_delete_att = on_delete_att
        self.on_archive = on_archive
        self.on_history = on_history
        self.on_action = on_action
        self.on_reschedule = on_reschedule
        self.on_reject_reschedule = on_reject_reschedule
        self.on_save_ref = on_save_ref
        self.on_submit_ref = on_submit_ref
        self.on_reassign = on_reassign
        self.can_review_fn = can_review_fn
        self.can_reassign_fn = can_reassign_fn
        self.is_admin = is_admin
        self._cooldown_until = 0.0
        self._cooldown_job = None

        self.title("Задача: вложения и обсуждение")
        fixed_size(self, "560x680")
        self.configure(bg=surf)
        self.attributes("-topmost", True)
        apply_win11_dark_titlebar(self, theme == "dark")

        head = tk.Frame(self, bg=surf, padx=14, pady=10)
        head.pack(side="top", fill="x")
        self.title_lbl = tk.Label(head, bg=surf, fg=ink, font=FONT_BOLD, wraplength=520, justify="left")
        self.title_lbl.pack(anchor="w")
        self.meta_lbl = tk.Label(head, bg=surf, fg=muted, font=FONT_SMALL, wraplength=520, justify="left")
        self.meta_lbl.pack(anchor="w", pady=(3, 0))

        # Top workflow & reschedule actions bar
        self.action_bar = tk.Frame(self, bg=surf, padx=14)
        self.action_bar.pack(side="top", fill="x", pady=(0, 8))

        # Completion reference (№ акта / № дела)
        ref_bar = tk.Frame(self, bg=alt, padx=12, pady=7, highlightthickness=1, highlightbackground=brd)
        ref_bar.pack(side="top", fill="x", padx=14, pady=(0, 6))
        tk.Label(ref_bar, text="Реквизит выполнения (вносит исполнитель: № акта / № дела):", bg=alt, fg=muted, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        ref_row = tk.Frame(ref_bar, bg=alt)
        ref_row.pack(fill="x", pady=(3, 0))
        self.ref_var = tk.StringVar(value=str(task.get("completion_ref") or ""))
        self.ref_entry = tk.Entry(
            ref_row, textvariable=self.ref_var, font=FONT_SMALL, relief="flat", bd=0,
            bg=surf, fg=ink, insertbackground=ink,
            highlightthickness=1, highlightbackground=brd, highlightcolor=accent,
        )
        self.ref_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.ref_entry.bind("<Return>", lambda _e: self._save_ref())
        self.submit_ref_btn = tk.Button(
            ref_row, text="Отправить", font=("Segoe UI", 9, "bold"), bg=accent, fg=accent_ink,
            relief="flat", padx=10, pady=3, cursor="hand2",
            command=self._submit_ref,
        )
        self.submit_ref_btn.pack(side="right", padx=(6, 0))
        tk.Button(
            ref_row, text="Сохранить", font=("Segoe UI", 9, "bold"), bg=hov, fg=ink,
            activebackground=brd, activeforeground=ink,
            relief="flat", padx=10, pady=3, cursor="hand2",
            command=self._save_ref,
        ).pack(side="right", padx=(6, 0))

        # Attachments panel
        att_bar = tk.Frame(self, bg=alt, padx=12, pady=7, highlightthickness=1, highlightbackground=brd)
        att_bar.pack(side="top", fill="x", padx=14, pady=(0, 6))
        att_top = tk.Frame(att_bar, bg=alt)
        att_top.pack(fill="x")
        self.att_title = tk.Label(att_top, text="Вложения (0/5)", bg=alt, fg=ink, font=FONT_SMALL_BOLD)
        self.att_title.pack(side="left")
        if self.on_history:
            tk.Button(
                att_top, text="История", font=("Segoe UI", 9, "bold"), bg=hov, fg=ink,
                activebackground=brd, activeforeground=ink,
                relief="flat", padx=9, pady=2, cursor="hand2",
                command=lambda: self.on_history(self.last_task, self),
            ).pack(side="right", padx=(6, 0))
        if self.on_archive:
            tk.Button(
                att_top, text="Архив (.zip)", font=("Segoe UI", 9, "bold"),
                bg=p["pill_bg"]["Новое"], fg=p["state_fg"]["Новое"],
                relief="flat", padx=9, pady=2, cursor="hand2",
                command=lambda: self.on_archive(self.last_task),
            ).pack(side="right", padx=(6, 0))
        if self.on_upload:
            tk.Button(
                att_top, text="+ Прикрепить", font=("Segoe UI", 9, "bold"), bg=accent, fg=accent_ink,
                relief="flat", padx=9, pady=2, cursor="hand2",
                command=self._pick_file,
            ).pack(side="right")
        self.att_list = tk.Frame(att_bar, bg=alt)
        self.att_list.pack(fill="x", pady=(4, 0))

        # Pin bottom message composer BEFORE packing the scrollable area so it is never clipped!
        self.bottom_bar = tk.Frame(self, bg=surf, padx=14, pady=10, highlightthickness=1, highlightbackground=brd)
        self.bottom_bar.pack(side="bottom", fill="x")
        self.msg_var = tk.StringVar()
        self.entry = tk.Entry(
            self.bottom_bar, textvariable=self.msg_var, font=FONT_MAIN, relief="flat", bd=0,
            bg=alt, fg=ink, insertbackground=ink,
            highlightthickness=1, highlightbackground=brd, highlightcolor=accent,
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.entry.bind("<Return>", lambda _e: self._send())
        self.send_btn = tk.Button(
            self.bottom_bar, text="Отправить", font=FONT_BOLD, bg=accent, fg=accent_ink,
            relief="flat", padx=14, pady=5, command=self._send, cursor="hand2",
        )
        self.send_btn.pack(side="right", padx=(8, 0))

        self.scroll = ScrollableFrame(self, bg=p["bg"])
        self.scroll.pack(side="top", fill="both", expand=True, padx=14, pady=6)

        configure_ttk_theme(self, p, accent)
        self.update_task(task)
        theme_controls(self, p, accent)
        self.entry.focus_set()

    def _save_ref(self):
        if self.on_save_ref:
            self.on_save_ref(self.task_id, self.ref_var.get().strip())

    def _submit_ref(self):
        if self.on_submit_ref:
            self.on_submit_ref(self.last_task, self.ref_var.get().strip())
        elif self.on_action:
            self._save_ref()
            self.on_action(self.last_task, "submit")

    def is_in_cooldown(self) -> bool:
        return time.monotonic() < self._cooldown_until

    def start_cooldown(self, seconds: float = MESSAGE_COOLDOWN_SEC):
        self._cooldown_until = time.monotonic() + float(seconds)
        if self._cooldown_job is not None:
            try:
                self.after_cancel(self._cooldown_job)
            except Exception:
                pass
            self._cooldown_job = None
        self._tick_cooldown()

    def _tick_cooldown(self):
        if not self.winfo_exists():
            return
        rem = self._cooldown_until - time.monotonic()
        if rem > 0.05:
            sec = max(1, int(rem + 0.999))
            self.send_btn.configure(state="disabled", text=f"Ждите ({sec}с)")
            self._cooldown_job = self.after(250, self._tick_cooldown)
        else:
            self._cooldown_job = None
            self.send_btn.configure(state="normal", text="Отправить")

    def _pick_file(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="Прикрепить файл к задаче (до 50 МБ)",
            filetypes=[
                ("Поддерживаемые файлы", "*.doc *.docx *.xls *.xlsx *.pdf *.png *.jpg *.jpeg *.webp *.bmp *.txt *.csv *.md *.rtf *.zip *.7z *.rar"),
                ("Все файлы", "*.*"),
            ],
        )
        if path and self.on_upload:
            self.on_upload(self.task_id, path, self)

    def update_task(self, task: Dict[str, Any]):
        self.last_task = task
        self.title_lbl.configure(text=safe_tk_text(task.get("title", "")))
        resp = task.get("assignee") or "не указан"
        co_list = task.get("coassignees") or []
        co_part = f" • Соисполнители: {', '.join(co_list)}" if co_list else ""
        req_d = task.get("requested_date") or ""
        req_part = f"\nЗапрос переноса на {req_d}: {task.get('requested_date_reason', '')}" if req_d else ""
        self.meta_lbl.configure(text=safe_tk_text(f"Ответственный: {resp}{co_part} • Срок: {task.get('date', '')}{req_part}"))
        if hasattr(self, "ref_var") and self.focus_get() != getattr(self, "ref_entry", None):
            self.ref_var.set(str(task.get("completion_ref") or ""))

        p = self.pal
        surf, alt, brd, ink, muted = p["surface"], p["surface_alt"], p["border"], p["ink"], p["muted"]

        # Rebuild top workflow & reschedule action bar
        for child in self.action_bar.winfo_children():
            child.destroy()
        done = bool(task.get("done"))
        review = bool(task.get("review"))
        in_prog = bool(task.get("in_progress"))
        is_pers = bool(task.get("is_personal"))
        req_d = task.get("requested_date") or ""
        if self.on_action:
            if not done and not review:
                if not in_prog:
                    tk.Button(
                        self.action_bar, text="▶  Взять в работу", font=("Segoe UI", 9, "bold"),
                        bg=p["pill_bg"]["В работе"], fg=p["state_fg"]["В работе"],
                        activebackground=p["hover"], activeforeground=p["state_fg"]["В работе"],
                        relief="flat", padx=10, pady=4, cursor="hand2",
                        command=lambda t=task: self.on_action(t, "start"),
                    ).pack(side="left", padx=(0, 6))
                sub_lbl = "✓  Завершить" if is_pers else "➤  Сдать на проверку"
                tk.Button(
                    self.action_bar, text=sub_lbl, font=("Segoe UI", 9, "bold"),
                    bg=self.accent, fg=self.accent_ink,
                    relief="flat", padx=11, pady=4, cursor="hand2",
                    command=lambda t=task: self.on_action(t, "submit"),
                ).pack(side="left", padx=(0, 6))
            elif review and self.can_review_fn and self.can_review_fn(task):
                tk.Button(
                    self.action_bar, text="✓  Принять", font=("Segoe UI", 9, "bold"),
                    bg=p["pill_bg"]["Принято"], fg=p["state_fg"]["Принято"],
                    relief="flat", padx=10, pady=4, cursor="hand2",
                    command=lambda t=task: self.on_action(t, "accept"),
                ).pack(side="left", padx=(0, 6))
                tk.Button(
                    self.action_bar, text="↩  На доработку", font=("Segoe UI", 9, "bold"),
                    bg=p["pill_bg"]["Просрочено"], fg=p["state_fg"]["Просрочено"],
                    relief="flat", padx=10, pady=4, cursor="hand2",
                    command=lambda t=task: self.on_action(t, "return"),
                ).pack(side="left", padx=(0, 6))
            elif done and (self.is_admin or is_pers):
                tk.Button(
                    self.action_bar, text="↺  Открыть заново", font=("Segoe UI", 9, "bold"),
                    bg=p["hover"], fg=ink,
                    relief="flat", padx=10, pady=4, cursor="hand2",
                    command=lambda t=task: self.on_action(t, "reopen"),
                ).pack(side="left", padx=(0, 6))
        if hasattr(self, "submit_ref_btn"):
            can_sub = (not done) and (not review)
            self.submit_ref_btn.configure(state="normal" if can_sub else "disabled")
        if not done:
            if req_d and self.is_admin and self.on_action:
                tk.Button(
                    self.action_bar, text=f"✓ Перенос ({format_card_date(req_d)})", font=("Segoe UI", 9, "bold"),
                    bg=p["pill_bg"]["На доработке"], fg=p["state_fg"]["На доработке"],
                    relief="flat", padx=9, pady=4, cursor="hand2",
                    command=lambda t=task: self.on_action(t, "approve_reschedule"),
                ).pack(side="left", padx=(0, 6))
                if self.on_reject_reschedule:
                    tk.Button(
                        self.action_bar, text="× Отклонить", font=("Segoe UI", 9, "bold"),
                        bg=p["pill_bg"]["Просрочено"], fg=p["state_fg"]["Просрочено"],
                        relief="flat", padx=8, pady=4, cursor="hand2",
                        command=lambda t=task: self.on_reject_reschedule(t),
                    ).pack(side="left", padx=(0, 6))
            elif not req_d and self.on_reschedule:
                tk.Button(
                    self.action_bar, text="◷  Перенос", font=("Segoe UI", 9, "bold"),
                    bg=p["hover"], fg=ink, activebackground=brd, activeforeground=ink,
                    relief="flat", padx=9, pady=4, cursor="hand2",
                    command=lambda t=task: self.on_reschedule(t),
                ).pack(side="left", padx=(0, 6))
            if self.on_reassign and self.can_reassign_fn and self.can_reassign_fn(task):
                tk.Button(
                    self.action_bar, text="⇄  Переназначить", font=("Segoe UI", 9, "bold"),
                    bg=p["hover"], fg=ink, activebackground=brd, activeforeground=ink,
                    relief="flat", padx=9, pady=4, cursor="hand2",
                    command=lambda t=task: self.on_reassign(t),
                ).pack(side="left", padx=(0, 6))

        atts = task.get("attachments") or []
        self.att_title.configure(text=f"Вложения ({len(atts)}/5)")
        for child in self.att_list.winfo_children():
            child.destroy()
        if not atts:
            tk.Label(self.att_list, text="Файлов пока нет (Word, Excel, PDF, изображения, тексты, архивы до 50 МБ)",
                     bg=alt, fg=muted, font=("Segoe UI", 8), anchor="w").pack(fill="x")
        else:
            for att in atts:
                row = tk.Frame(self.att_list, bg=surf, padx=6, pady=2)
                row.pack(fill="x", pady=1)
                raw_n = str(att.get("original_name", ""))
                disp_n = (raw_n[:42] + "…") if len(raw_n) > 43 else raw_n
                lbl = f"{disp_n}  ({_fmt_size(int(att.get('size_bytes', 0)))})"
                tk.Label(row, text=safe_tk_text(lbl), bg=surf, fg=ink, font=("Segoe UI", 8), anchor="w").pack(side="left", fill="x", expand=True)
                if self.on_delete_att:
                    tk.Button(row, text="×", font=("Segoe UI", 9, "bold"),
                              bg=p["pill_bg"]["Просрочено"], fg=p["state_fg"]["Просрочено"],
                              relief="flat", padx=6, pady=0, cursor="hand2",
                              command=lambda a=att: self.on_delete_att(a, self)).pack(side="right", padx=(4, 0))
                if self.on_download:
                    tk.Button(row, text="Скачать", font=("Segoe UI", 8, "bold"),
                              bg=p["pill_bg"]["Новое"], fg=p["state_fg"]["Новое"],
                              relief="flat", padx=8, pady=1, cursor="hand2",
                              command=lambda a=att: self.on_download(a, self)).pack(side="right")

        self.scroll.clear()
        questions = task.get("questions") or []
        if not questions:
            tk.Label(
                self.scroll.inner,
                text="Вопросов по этой задаче пока нет.\nНапишите вопрос ниже — он сразу появится на сервере.",
                bg=p["bg"], fg=muted, font=FONT_SMALL, justify="center", pady=30,
            ).pack(fill="x")
        else:
            for q in questions:
                is_mine = q.get("author", "").strip().lower() == self.current_login.strip().lower()
                qbg = p["pill_bg"]["Новое"] if q.get("is_admin") else (p["pill_bg"]["Принято"] if is_mine else surf)
                box = tk.Frame(self.scroll.inner, bg=qbg, highlightbackground=brd, highlightthickness=1, padx=10, pady=6)
                box.pack(fill="x", padx=8, pady=4)
                tk.Label(
                    box, text=safe_tk_text(f"{q.get('author', 'Пользователь')} • {q.get('created_at', '')}"),
                    bg=qbg, fg=muted, font=FONT_SMALL_BOLD, anchor="w",
                ).pack(fill="x")
                tk.Label(
                    box, text=safe_tk_text(q.get("text", "")),
                    bg=qbg, fg=ink, font=FONT_MAIN, wraplength=440, justify="left", anchor="w",
                ).pack(fill="x", pady=(2, 0))

        for area in (self.action_bar, self.att_list, self.scroll.inner):
            theme_controls(area, p, self.accent)
        if hasattr(self, "_dpi"):
            scale_dialog(self, self._dpi)  # The rows above were just built for the screen of the main window.
        self.scroll.update_idletasks()
        self.scroll.canvas.yview_moveto(1.0)

    def _send(self):
        if self.is_in_cooldown():
            return
        text = self.msg_var.get().strip()
        if not text:
            return
        self.on_send(self.task_id, text)


# =========================================================================
#  Главный виджет Windows 10/11
# =========================================================================
def windows_theme():
    if sys.platform == "win32":
        try:
            import winreg
            key_name = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_name) as key:
                if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0:
                    return "dark"
        except OSError:
            pass
    return "light"


def resolved_theme(cfg):
    value = cfg.get("theme")
    if value == "system":
        return windows_theme()
    return "dark" if value == "dark" else "light"


def system_color(cfg):
    custom = cfg.get("custom_color")
    if isinstance(custom, str) and len(custom) == 7 and custom.startswith("#"):
        try:
            int(custom[1:], 16)
            return custom
        except ValueError:
            pass
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
                try:
                    n = winreg.QueryValueEx(key, "AccentColor")[0]
                    return "#{:02x}{:02x}{:02x}".format(n & 255, (n >> 8) & 255, (n >> 16) & 255)
                except OSError:
                    return "#{:06x}".format(winreg.QueryValueEx(key, "ColorizationColor")[0] & 0xffffff)
        except OSError:
            pass
    return "#2563EB"


def relative_luminance(color):
    rgb = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    return sum(w * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4)
               for w, x in zip((.2126, .7152, .0722), rgb))


def contrast_ratio(first, second):
    a, b = sorted((relative_luminance(first), relative_luminance(second)))
    return (b + .05) / (a + .05)


def contrast(color):
    # Pick the stronger foreground, with actual WCAG luminance rather than
    # a fixed midpoint. Pure black is only needed for a narrow mid-tone range.
    preferred = max(("#101820", "#FFFFFF"), key=lambda fg: contrast_ratio(fg, color))
    return preferred if contrast_ratio(preferred, color) >= 4.5 else "#000000"


def readable_accent(accent, background):
    """Keep the original hue for small labels/icons if it already contrasts."""
    if contrast_ratio(accent, background) >= 4.5:
        return accent
    target = max(("#000000", "#FFFFFF"), key=lambda fg: contrast_ratio(fg, background))
    rgb, dest = _hex_rgb(accent), _hex_rgb(target)
    for step in range(1, 21):
        color = "#" + "".join(f"{round(src + (end - src) * step / 20):02x}" for src, end in zip(rgb, dest))
        if contrast_ratio(color, background) >= 4.5:
            return color
    return target


def configure_ttk_theme(root, p, accent):
    """ttk widgets use a single controllable theme, including readonly combos."""
    style = ttk.Style(root)
    if "clam" in style.theme_names() and style.theme_use() != "clam":
        style.theme_use("clam")
    ink, alt, hov, brd, muted = p["ink"], p["surface_alt"], p["hover"], p["border"], p["muted"]
    active_ink = contrast(accent)
    style.configure("TCombobox", fieldbackground=alt, background=hov,
                    foreground=ink, arrowcolor=muted, bordercolor=brd,
                    lightcolor=brd, darkcolor=brd, padding=4,
                    selectbackground=accent, selectforeground=active_ink)
    style.map("TCombobox",
              fieldbackground=[("disabled", p["bg"]), ("readonly", alt), ("!disabled", alt)],
              foreground=[("disabled", p["disabled_fg"]), ("readonly", ink), ("!disabled", ink)],
              background=[("active", brd), ("readonly", hov)],
              bordercolor=[("focus", readable_accent(accent, alt))],
              selectbackground=[("!disabled", accent)], selectforeground=[("!disabled", active_ink)])
    for name in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(name, background=brd, troughcolor=p["surface"], bordercolor=p["surface"],
                        lightcolor=brd, darkcolor=brd, arrowcolor=muted, relief="flat", gripcount=0,
                        borderwidth=0)
        style.map(name, background=[("active", muted), ("pressed", accent)])
    # Tk combobox's dropdown is a classic Listbox, not part of ttk's style map.
    for name, value in (("background", p["surface"]), ("foreground", ink),
                        ("selectBackground", accent), ("selectForeground", active_ink)):
        root.option_add("*TCombobox*Listbox." + name, value)
    return style


def theme_controls(widget, p, accent, *, include_toplevels=True):
    """Give native controls coherent focus, hover, selection and disabled states."""
    focus = readable_accent(accent, p["surface"])
    if isinstance(widget, tk.Menu):
        widget.configure(bg=p["surface"], fg=p["ink"], activebackground=accent,
                         activeforeground=contrast(accent), disabledforeground=p["disabled_fg"],
                         selectcolor=focus, bd=1, relief="solid")
    elif isinstance(widget, (tk.Button, tk.Menubutton, tk.Checkbutton, tk.Radiobutton)):
        widget._poryadok_palette = p
        bg = str(widget.cget("bg"))
        primary = bg.lower() == accent.lower() and str(widget.cget("fg")).lower() == contrast(accent).lower()
        # Opaque vector icons have antialiasing already blended into their background.
        has_image = bool(widget.cget("image"))
        active_bg = _shade_hex(accent, .85) if primary else (bg if has_image else p["hover"])
        active_fg = contrast(active_bg) if primary else p["ink"]
        widget.configure(activebackground=active_bg, activeforeground=active_fg,
                         disabledforeground=contrast(bg) if primary else p["disabled_fg"],
                         highlightbackground=bg, highlightcolor=focus, highlightthickness=1,
                         takefocus=True)
        if isinstance(widget, (tk.Checkbutton, tk.Radiobutton)):
            widget.configure(selectcolor=p["surface_alt"])
    elif isinstance(widget, ttk.Combobox):
        # Refresh an already-created popdown too (the option DB is only initial).
        try:
            pop = widget.tk.call("ttk::combobox::PopdownWindow", str(widget))
            widget.tk.call(pop + ".f.l", "configure", "-background", p["surface"],
                           "-foreground", p["ink"], "-selectbackground", accent,
                           "-selectforeground", contrast(accent))
        except tk.TclError:
            pass
    elif isinstance(widget, (tk.Entry, tk.Text, tk.Listbox)):
        options = dict(selectbackground=accent, selectforeground=contrast(accent),
                       highlightbackground=p["border"], highlightcolor=focus, highlightthickness=1)
        if isinstance(widget, tk.Entry):
            options.update(disabledbackground=p["bg"], readonlybackground=p["surface_alt"],
                           disabledforeground=p["disabled_fg"], insertbackground=p["ink"])
        elif isinstance(widget, tk.Text):
            options["insertbackground"] = p["ink"]
        widget.configure(**options)
    elif isinstance(widget, tk.Scale):
        widget.configure(activebackground=accent, highlightbackground=p["surface"], highlightcolor=focus,
                         troughcolor=p["trough"], takefocus=True, highlightthickness=1)
    for child in widget.winfo_children():
        if isinstance(child, tk.Toplevel) and not include_toplevels:
            continue
        theme_controls(child, p, accent, include_toplevels=include_toplevels)


def recolor_dialog(win, old, new, accent, *, old_accent=None):
    """Recolour existing widgets in place: drafts, focus and scroll stay intact."""
    color_map = {}
    for key in ("bg", "surface", "surface_alt", "hover", "border", "trough", "ink", "muted", "icon",
                "unread_bg", "unread_fg", "disabled_fg", "over_fg", "done_fg"):
        color_map.setdefault(old[key].lower(), new[key])
    for key in ("pill_bg", "state_fg", "tint", "edge"):
        for role, value in old[key].items():
            color_map.setdefault(value.lower(), new[key][role])
    def recolor(widget):
        opts = {}
        primary = False
        if old_accent and isinstance(widget, (tk.Button, tk.Menubutton, tk.Label)) and "bg" in widget.keys():
            if (str(widget.cget("bg")).lower() == old_accent.lower()
                    and str(widget.cget("fg")).lower() == contrast(old_accent).lower()):
                primary = True
                opts.update(bg=accent, fg=contrast(accent))
        for option in ("background", "foreground", "highlightbackground", "highlightcolor",
                       "insertbackground", "troughcolor"):
            if option in widget.keys() and not (primary and option in ("background", "foreground")):
                key = str(widget.cget(option)).lower()
                if key in color_map:
                    opts[option] = color_map[key]
        if opts:
            widget.configure(**opts)
        if isinstance(widget, tk.Toplevel):
            apply_win11_dark_titlebar(widget, new is THEMES["dark"])
            if isinstance(widget, TaskQuestionsDialog):
                widget.theme = "dark" if new is THEMES["dark"] else "light"
                widget.pal = new
                widget.accent = accent
                widget.accent_ink = contrast(accent)
        for child in widget.winfo_children():
            recolor(child)
    recolor(win)
    theme_controls(win, new, accent)


def rounded_panel(parent, background, padding=(11, 8), radius=14, border=None, outer_edge=None):
    outer = tk.Canvas(parent, bg=background, bd=0, highlightthickness=0, width=1, height=1)
    body = tk.Frame(outer, bg="white")
    body.pack(fill="both", expand=True, padx=padding[0], pady=padding[1])

    def _draw_rr(x0, y0, x1, y1, r, fill, tag):
        r = max(1, min(r, (x1 - x0) // 2, (y1 - y0) // 2))
        opts = dict(fill=fill, outline="", tags=tag)
        outer.create_oval(x0, y0, x0 + 2 * r, y0 + 2 * r, **opts)
        outer.create_oval(x1 - 2 * r, y0, x1, y0 + 2 * r, **opts)
        outer.create_oval(x0, y1 - 2 * r, x0 + 2 * r, y1, **opts)
        outer.create_oval(x1 - 2 * r, y1 - 2 * r, x1, y1, **opts)
        outer.create_rectangle(x0 + r, y0, x1 - r, y1, **opts)
        outer.create_rectangle(x0, y0 + r, x1, y1 - r, **opts)

    state = {"border": border, "outer_edge": outer_edge}

    def draw(e=None):
        w = e.width if e is not None else outer.winfo_width()
        h = e.height if e is not None else outer.winfo_height()
        if w < 4 or h < 4:
            return
        outer.delete("edge_outer")
        outer.delete("edge_border")
        outer.delete("edge")
        inset = 0
        if state["outer_edge"]:
            _draw_rr(0, 0, w, h, radius, state["outer_edge"], "edge_outer")
            inset = 1
        if state["border"]:
            _draw_rr(inset, inset, w - inset, h - inset, max(2, radius - inset), state["border"], "edge_border")
            inset += 2
        _draw_rr(inset, inset, w - inset, h - inset, max(2, radius - inset), body["bg"], "edge")

    def set_panel_colors(bg_hex, body_bg, border_hex=None, outer_edge_hex=None):
        outer.configure(bg=bg_hex)
        body.configure(bg=body_bg)
        state["border"] = border_hex
        state["outer_edge"] = outer_edge_hex
        draw()

    outer.set_panel_colors = set_panel_colors
    outer.bind("<Configure>", draw)
    return outer, body


def _hex_rgb(color: str) -> Tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _shade_hex(color: str, factor: float) -> str:
    r, g, b = _hex_rgb(color)
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, round(r * factor))),
        max(0, min(255, round(g * factor))),
        max(0, min(255, round(b * factor))),
    )


def _render_fab_image(size: int, bg_hex: str, fill_hex: str, ink_hex: str) -> tk.PhotoImage:
    """Рендерит сглаженную круглую кнопку '+' с мягкой тенью средствами стандартной библиотеки."""
    img = tk.PhotoImage(width=size, height=size)
    bg_r, bg_g, bg_b = _hex_rgb(bg_hex)
    fl_r, fl_g, fl_b = _hex_rgb(fill_hex)
    in_r, in_g, in_b = _hex_rgb(ink_hex)
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0 - 1.0
    rad = size * 0.43
    arm = size * 0.175
    thick = 1.05
    rows = []
    for y in range(size):
        row = []
        dy = y - cy
        dys = y - (cy + 2.2)
        for x in range(size):
            dx = x - cx
            r, g, b = float(bg_r), float(bg_g), float(bg_b)
            # Soft subtle drop shadow under the button
            ds = (dx * dx + dys * dys) ** 0.5 - (rad - 0.5)
            if ds < 3.6:
                t = max(0.0, 1.0 - max(0.0, ds) / 3.6)
                sa = t * t * 0.16
                r = r * (1.0 - sa) + 28.0 * sa
                g = g * (1.0 - sa) + 56.0 * sa
                b = b * (1.0 - sa) + 110.0 * sa
            # Anti-aliased main circle
            dc = (dx * dx + dy * dy) ** 0.5 - rad
            if dc < 1.0:
                ca = 1.0 if dc <= -0.5 else max(0.0, min(1.0, 0.5 - dc))
                r = r * (1.0 - ca) + fl_r * ca
                g = g * (1.0 - ca) + fl_g * ca
                b = b * (1.0 - ca) + fl_b * ca
                # Anti-aliased '+' with rounded capsule ends
                ax = abs(dx)
                ay = abs(dy)
                dh = ((max(0.0, ax - arm) ** 2) + dy * dy) ** 0.5 - thick
                dv = (dx * dx + (max(0.0, ay - arm) ** 2)) ** 0.5 - thick
                dp = dh if dh < dv else dv
                if dp < 1.0:
                    pa = 1.0 if dp <= -0.5 else max(0.0, min(1.0, 0.5 - dp))
                    r = r * (1.0 - pa) + in_r * pa
                    g = g * (1.0 - pa) + in_g * pa
                    b = b * (1.0 - pa) + in_b * pa
            row.append(f"#{int(r + 0.5):02x}{int(g + 0.5):02x}{int(b + 0.5):02x}")
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    return img


class CircleFab(tk.Label):
    """Сглаженная круглая акцентная кнопка '+' для нижней панели."""

    def __init__(self, parent, command, color, ink, size=50):
        super().__init__(parent, bg=parent["bg"], bd=0, highlightthickness=1,
                         highlightbackground=parent["bg"], highlightcolor=color,
                         takefocus=True, cursor="hand2")
        self._command = command
        self._color = color
        self._ink = ink
        self._size = size
        self._disabled = False
        self._hovered = False
        self._img_normal = None
        self._img_hover = None
        self._img_disabled = None
        self._rebuild_images()
        self.bind("<Button-1>", self._on_click)
        self.bind("<Return>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _bg_hex(self) -> str:
        bg = str(self.cget("bg"))
        return bg if bg.startswith("#") and len(bg) == 7 else "#FFFFFF"

    def _rebuild_images(self):
        bg = self._bg_hex()
        self._img_normal = _render_fab_image(self._size, bg, self._color, self._ink)
        hover = _shade_hex(self._color, 0.88)
        self._img_hover = _render_fab_image(self._size, bg, hover, contrast(hover))
        disabled = "#64748B"
        self._img_disabled = _render_fab_image(self._size, bg, disabled, contrast(disabled))
        self._apply_image()

    def _apply_image(self):
        img = self._img_disabled if self._disabled else (self._img_hover if self._hovered else self._img_normal)
        super().configure(image=img)

    def set_colors(self, color, ink):
        self._color, self._ink = color, ink
        self._rebuild_images()

    def set_bg(self, bg_hex):
        super().configure(bg=bg_hex, highlightbackground=bg_hex,
                          highlightcolor=readable_accent(self._color, bg_hex))
        self._rebuild_images()

    def _on_enter(self, _e=None):
        self._hovered = True
        self._apply_image()

    def _on_leave(self, _e=None):
        self._hovered = False
        self._apply_image()

    def _on_click(self, _e=None):
        if not self._disabled and self._command:
            self._command()

    def invoke(self):
        self._on_click()

    def configure(self, cnf=None, **kw):
        if "state" in kw:
            self._disabled = kw.pop("state") == "disabled"
            self._apply_image()
        if kw or cnf:
            super().configure(cnf, **kw)


def _render_knob_image(size: int, bg_hex: str, ring_hex: str) -> tk.PhotoImage:
    """Рендерит сглаженный круглый белый бегунок с цветным кольцом для AlphaSlider."""
    img = tk.PhotoImage(width=size, height=size)
    bg_r, bg_g, bg_b = _hex_rgb(bg_hex)
    rg_r, rg_g, rg_b = _hex_rgb(ring_hex)
    c = (size - 1) / 2.0
    r_out = size * 0.44
    r_in = r_out - 2.3
    rows = []
    for y in range(size):
        row = []
        dy = y - c
        for x in range(size):
            dx = x - c
            dist = (dx * dx + dy * dy) ** 0.5
            r, g, b = float(bg_r), float(bg_g), float(bg_b)
            # Outer ring edge
            d_out = dist - r_out
            if d_out < 1.0:
                a_out = 1.0 if d_out <= -0.5 else max(0.0, min(1.0, 0.5 - d_out))
                r = r * (1.0 - a_out) + rg_r * a_out
                g = g * (1.0 - a_out) + rg_g * a_out
                b = b * (1.0 - a_out) + rg_b * a_out
                # Inner white center
                d_in = dist - r_in
                if d_in < 1.0:
                    a_in = 1.0 if d_in <= -0.5 else max(0.0, min(1.0, 0.5 - d_in))
                    r = r * (1.0 - a_in) + 255.0 * a_in
                    g = g * (1.0 - a_in) + 255.0 * a_in
                    b = b * (1.0 - a_in) + 255.0 * a_in
            row.append(f"#{int(r + 0.5):02x}{int(g + 0.5):02x}{int(b + 0.5):02x}")
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    return img


class AlphaSlider(tk.Canvas):
    """Тонкий скруглённый слайдер прозрачности со сглаженным круглым белым бегунком."""

    def __init__(self, parent, variable, from_=0, to=80, color="#2A5CA8",
                 trough="#C8D6E8", command=None):
        super().__init__(parent, height=22, bg=parent["bg"], bd=0, highlightthickness=0, cursor="hand2")
        self._var = variable
        self._from = from_
        self._to = to
        self._color = color
        self._trough = trough
        self._command = command
        self._value = max(from_, min(to, int(variable.get() or 0)))
        self._knob_img = _render_knob_image(18, self._bg_hex(), color)
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._on_drag)
        self.bind("<B1-Motion>", self._on_drag)

    def _bg_hex(self) -> str:
        bg = str(self.cget("bg"))
        return bg if bg.startswith("#") and len(bg) == 7 else BG

    def _pad(self):
        return 10

    def _redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), 40)
        h = max(self.winfo_height(), 22)
        cy = h // 2
        p = self._pad()
        span = max(1, w - 2 * p)
        ratio = (self._value - self._from) / max(1, self._to - self._from)
        kx = p + ratio * span
        self.create_line(p, cy, w - p, cy, fill=self._trough, width=4, capstyle="round")
        if kx > p + 1:
            self.create_line(p, cy, kx, cy, fill=self._color, width=4, capstyle="round")
        self.create_image(kx, cy, image=self._knob_img)

    def _on_drag(self, event):
        w = max(self.winfo_width(), 40)
        p = self._pad()
        span = max(1, w - 2 * p)
        ratio = max(0.0, min(1.0, (event.x - p) / span))
        val = round(self._from + ratio * (self._to - self._from))
        self.set(val)

    def sync(self, value):
        val = max(self._from, min(self._to, int(float(value))))
        self._value = val
        if self._var.get() != val:
            self._var.set(val)
        self._redraw()

    def set(self, value):
        val = max(self._from, min(self._to, int(float(value))))
        self._value = val
        if self._var.get() != val:
            self._var.set(val)
        self._redraw()
        if self._command:
            self._command(val)

    def set_color(self, color):
        self._color = color
        self._knob_img = _render_knob_image(18, self._bg_hex(), color)
        self._redraw()

    def set_theme(self, bg_hex, trough_hex):
        self.configure(bg=bg_hex)
        self._trough = trough_hex
        self._knob_img = _render_knob_image(18, bg_hex, self._color)
        self._redraw()


THEMES = {
    "light": {
        "bg": "#F1F5F9",
        "surface": "#FFFFFF",
        "surface_alt": "#F8FAFC",
        "hover": "#E9EFF6",
        "border": "#D9E2ED",
        "trough": "#CBD5E1",
        "ink": "#0F172A",
        "muted": "#52637A",
        "icon": "#334155",
        "progress": "#10B981",
        "progress_bg": "#D9E2ED",
        "online": "#047857",
        "offline": "#BE123C",
        "connecting": "#92400E",
        "unread_bg": "#FCE7EA",
        "unread_fg": "#9F1239",
        "disabled_fg": "#52637A",
        "kpi": ("#0F172A", "#0369A1", "#6D28D9", "#BE123C"),
        "over_fg": "#BE123C",
        "done_fg": "#047857",
        "state_fg": {
            "Принято": "#047857",
            "Выполнено": "#047857",
            "На проверке": "#6D28D9",
            "На доработке": "#92400E",
            "Просрочено": "#BE123C",
            "В работе": "#0369A1",
            "Новое": "#1D4ED8",
        },
        "tint": {
            "Просрочено": "#FFF5F7",
            "В работе": "#FFFFFF",
            "На проверке": "#FFFFFF",
            "Новое": "#FFFFFF",
            "Принято": "#F8FAFC",
            "Выполнено": "#F8FAFC",
            "На доработке": "#FFFDF5",
        },
        "edge": {
            "Просрочено": "#FECDD3",
            "В работе": "#BAE6FD",
            "На проверке": "#DDD6FE",
            "Новое": "#D9E2ED",
            "Принято": "#D1FAE5",
            "Выполнено": "#D1FAE5",
            "На доработке": "#FDE68A",
        },
        "pill_bg": {
            "Просрочено": "#FFE4E6",
            "В работе": "#E0F2FE",
            "На проверке": "#F3E8FF",
            "Новое": "#EFF6FF",
            "Принято": "#D1FAE5",
            "Выполнено": "#D1FAE5",
            "На доработке": "#FEF3C7",
        },
    },
    "dark": {
        "bg": "#101722",
        "surface": "#192333",
        "surface_alt": "#202C3E",
        "hover": "#2B3A50",
        "border": "#34455E",
        "trough": "#3B4D65",
        "ink": "#E9EFF6",
        "muted": "#A3B3C9",
        "icon": "#CBD5E1",
        "progress": "#10B981",
        "progress_bg": "#2B3A50",
        "online": "#34D399",
        "offline": "#FB7185",
        "connecting": "#FBBF24",
        "unread_bg": "#3B2030",
        "unread_fg": "#FDA4AF",
        "disabled_fg": "#A3B3C9",
        "kpi": ("#E9EFF6", "#38BDF8", "#C084FC", "#FB7185"),
        "over_fg": "#FB7185",
        "done_fg": "#34D399",
        "state_fg": {
            "Принято": "#34D399",
            "Выполнено": "#34D399",
            "На проверке": "#C084FC",
            "На доработке": "#FBBF24",
            "Просрочено": "#FB7185",
            "В работе": "#38BDF8",
            "Новое": "#60A5FA",
        },
        "tint": {
            "Просрочено": "#231520",
            "В работе": "#192333",
            "На проверке": "#192333",
            "Новое": "#192333",
            "Принято": "#172130",
            "Выполнено": "#172130",
            "На доработке": "#231E15",
        },
        "edge": {
            "Просрочено": "#5C2234",
            "В работе": "#1E4566",
            "На проверке": "#412A6E",
            "Новое": "#34455E",
            "Принято": "#1A473B",
            "Выполнено": "#1A473B",
            "На доработке": "#5C4219",
        },
        "pill_bg": {
            "Просрочено": "#3B1522",
            "В работе": "#0C2D48",
            "На проверке": "#261844",
            "Новое": "#112B4A",
            "Принято": "#0E2F26",
            "Выполнено": "#0E2F26",
            "На доработке": "#3B280D",
        },
    },
}

DENSITIES = {
    "spacious": {"card_pad": (14, 11), "card_pady": 6, "info_pady": (6, 1), "row_h": 44, "title_font": ("Segoe UI", 11, "bold")},
    "compact": {"card_pad": (10, 5), "card_pady": 2, "info_pady": (2, 0), "row_h": 30, "title_font": ("Segoe UI", 9, "bold")},
    "comfortable": {"card_pad": (12, 8), "card_pady": 4, "info_pady": (4, 0), "row_h": 36, "title_font": ("Segoe UI", 10, "bold")},
}

BG = THEMES["light"]["bg"]
INK = THEMES["light"]["ink"]
MUTED = THEMES["light"]["muted"]
TINT = THEMES["light"]["tint"]
CARD_EDGE = THEMES["light"]["edge"]
STATE_PILL_BG = THEMES["light"]["pill_bg"]
MONTHS_SHORT_RU = ("", "янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")


def format_card_date(iso_date: str) -> str:
    if not iso_date:
        return ""
    today = datetime.date.today()
    if iso_date == today.isoformat():
        return "Сегодня"
    if iso_date == (today - datetime.timedelta(days=1)).isoformat():
        return "Вчера"
    try:
        dt = datetime.date.fromisoformat(iso_date)
    except ValueError:
        return ".".join(reversed(iso_date.split("-")))
    if dt.year == today.year:
        return f"{dt.day} {MONTHS_SHORT_RU[dt.month]}"
    return dt.strftime("%d.%m.%Y")


def overdue(t):
    return not t.get("done") and bool(t.get("date")) and t["date"] < datetime.date.today().isoformat()


def task_state(t, theme="light"):
    fg = THEMES.get(theme, THEMES["light"])["state_fg"]
    if t.get("done"):
        label = "Принято" if t.get("accepted") else "Выполнено"
        return label, fg[label]
    if t.get("review"):
        return "На проверке", fg["На проверке"]
    if t.get("returned"):
        return "На доработке", fg["На доработке"]
    if overdue(t):
        return "Просрочено", fg["Просрочено"]
    if t.get("in_progress"):
        return "В работе", fg["В работе"]
    return "Новое", fg["Новое"]


def _dist_seg(px: float, py: float, x0: float, y0: float, x1: float, y1: float) -> float:
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy
    if l2 <= 1e-9:
        return ((px - x0) ** 2 + (py - y0) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / l2))
    qx, qy = x0 + t * dx, y0 + t * dy
    return ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5


def _render_aa_icon(size: int, bg_hex: str, fg_hex: str, segs, circles=(), dots=(), stroke_r: float = 0.85) -> tk.PhotoImage:
    """Рендерит сглаженную векторную иконку (SDF-антиалиасинг) в координатах 0..20."""
    img = tk.PhotoImage(width=size, height=size)
    bg_r, bg_g, bg_b = _hex_rgb(bg_hex)
    fg_r, fg_g, fg_b = _hex_rgb(fg_hex)
    k = 20.0 / max(1, size)
    sr = stroke_r
    rows = []
    for y in range(size):
        py = (y + 0.5) * k
        row = []
        for x in range(size):
            px = (x + 0.5) * k
            d = 99.0
            for x0, y0, x1, y1 in segs:
                ds = _dist_seg(px, py, x0, y0, x1, y1) - sr
                if ds < d:
                    d = ds
            for cx, cy, rad in circles:
                dc = abs(((px - cx) ** 2 + (py - cy) ** 2) ** 0.5 - rad) - sr
                if dc < d:
                    d = dc
            for cx, cy, rad in dots:
                dd = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5 - rad
                if dd < d:
                    d = dd
            # Convert distance in 0..20 space to pixel space for crisp 1px AA feather
            dp = d / k
            if dp <= -0.5:
                cov = 1.0
            elif dp >= 0.5:
                cov = 0.0
            else:
                cov = 0.5 - dp
            r = bg_r * (1.0 - cov) + fg_r * cov
            g = bg_g * (1.0 - cov) + fg_g * cov
            b = bg_b * (1.0 - cov) + fg_b * cov
            row.append(f"#{int(r + 0.5):02x}{int(g + 0.5):02x}{int(b + 0.5):02x}")
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    return img


def _render_circle_glyph(name: str, color: str, bg_hex: str, scale: float = 1.0) -> tk.PhotoImage:
    """Сглаженные круглые иконки (ring, checked, alpha) с антиалиасингом по фону."""
    base = 22 if name in ("ring", "checked") else 20
    size = max(16, int(round(base * scale)))
    img = tk.PhotoImage(width=size, height=size)
    bg_r, bg_g, bg_b = _hex_rgb(bg_hex)
    fg_r, fg_g, fg_b = _hex_rgb(color)
    chk_r, chk_g, chk_b = _hex_rgb(contrast(color))
    c = (size - 1) / 2.0
    r_out = (9.0 if name in ("ring", "checked") else 7.8) * scale
    r_in = r_out - (1.7 if name in ("ring", "checked") else 1.6) * scale
    rows = []
    for y in range(size):
        row = []
        dy = y - c
        for x in range(size):
            dx = x - c
            dist = (dx * dx + dy * dy) ** 0.5
            r, g, b = float(bg_r), float(bg_g), float(bg_b)
            d_out = dist - r_out
            if d_out < 1.0:
                a_out = 1.0 if d_out <= -0.5 else max(0.0, min(1.0, 0.5 - d_out))
                if name == "checked":
                    cov = a_out
                elif name == "alpha" and dx < 0:
                    cov = a_out
                else:
                    d_in = r_in - dist
                    a_in = 1.0 if d_in <= -0.5 else max(0.0, min(1.0, 0.5 - d_in))
                    cov = a_out * a_in
                r = r * (1.0 - cov) + fg_r * cov
                g = g * (1.0 - cov) + fg_g * cov
                b = b * (1.0 - cov) + fg_b * cov
            if name == "checked":
                # Anti-aliased checkmark inside filled circle
                k = 22.0 / max(1, size)
                px, py = (x + 0.5) * k, (y + 0.5) * k
                d_chk = min(_dist_seg(px, py, 6.5, 11.2, 9.6, 14.3), _dist_seg(px, py, 9.6, 14.3, 15.5, 7.8)) - 1.05
                dp = d_chk / k
                if dp < 0.5:
                    ca = 1.0 if dp <= -0.5 else max(0.0, min(1.0, 0.5 - dp))
                    r = r * (1.0 - ca) + chk_r * ca
                    g = g * (1.0 - ca) + chk_g * ca
                    b = b * (1.0 - ca) + chk_b * ca
            row.append(f"#{int(r + 0.5):02x}{int(g + 0.5):02x}{int(b + 0.5):02x}")
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    return img


def glyph(name, color=MUTED, bg=BG, scale: float = 1.0):
    if name in ("ring", "checked", "alpha"):
        return _render_circle_glyph(name, color, bg, scale=scale)
    base = 16 if name == "chat" else 20
    size = max(14, int(round(base * scale)))
    if name == "sun":
        rays = [(10, 1.4, 10, 3.8), (10, 16.2, 10, 18.6),
                (1.4, 10, 3.8, 10), (16.2, 10, 18.6, 10),
                (4, 4, 5.7, 5.7), (14.3, 14.3, 16, 16),
                (4, 16, 5.7, 14.3), (14.3, 5.7, 16, 4)]
        return _render_aa_icon(size, bg, color, rays, circles=[(10, 10, 4.2)], stroke_r=.8)
    if name == "moon":
        points = [(12, 2.5), (7.5, 3.4), (4.1, 6.5), (2.9, 10.8), (4.7, 15),
                  (8.5, 17.4), (13.1, 17.1), (16.5, 14.3), (17.7, 10.7),
                  (14.5, 12.2), (10.4, 11.6), (8.8, 8.3), (9.5, 4.9), (12, 2.5)]
        return _render_aa_icon(size, bg, color, [(x, y, u, v) for (x,y),(u,v) in zip(points,points[1:])], stroke_r=.8)
    if name == "menu":
        return _render_aa_icon(size, bg, color, [(2.5, 5.0, 17.5, 5.0), (2.5, 10.0, 17.5, 10.0), (2.5, 15.0, 17.5, 15.0)], stroke_r=0.95)
    if name == "tasks":
        segs = [
            (3.0, 3.0, 17.0, 3.0), (17.0, 3.0, 17.0, 17.0),
            (17.0, 17.0, 3.0, 17.0), (3.0, 17.0, 3.0, 3.0),
            (6.2, 10.4, 9.0, 13.2), (9.0, 13.2, 14.2, 7.2),
        ]
        return _render_aa_icon(size, bg, color, segs, stroke_r=0.85)
    if name == "calendar":
        segs = [
            (2.8, 4.2, 17.2, 4.2), (17.2, 4.2, 17.2, 17.2),
            (17.2, 17.2, 2.8, 17.2), (2.8, 17.2, 2.8, 4.2),
            (2.8, 8.2, 17.2, 8.2), (6.5, 2.0, 6.5, 5.2), (13.5, 2.0, 13.5, 5.2),
        ]
        return _render_aa_icon(size, bg, color, segs, dots=[(10.0, 12.6, 1.35)], stroke_r=0.82)
    if name == "table":
        segs = [
            (2.8, 3.2, 17.2, 3.2), (17.2, 3.2, 17.2, 16.8),
            (17.2, 16.8, 2.8, 16.8), (2.8, 16.8, 2.8, 3.2),
            (2.8, 7.8, 17.2, 7.8), (2.8, 12.3, 17.2, 12.3), (8.2, 7.8, 8.2, 16.8),
        ]
        return _render_aa_icon(size, bg, color, segs, stroke_r=0.78)
    if name == "chat":
        segs = [
            (2.5, 3.0, 17.5, 3.0), (17.5, 3.0, 17.5, 13.5),
            (17.5, 13.5, 8.2, 13.5), (8.2, 13.5, 4.2, 17.2),
            (4.2, 17.2, 4.2, 13.5), (4.2, 13.5, 2.5, 13.5), (2.5, 13.5, 2.5, 3.0),
        ]
        return _render_aa_icon(size, bg, color, segs, stroke_r=0.9)
    if name == "pin":
        segs = [
            (11.5, 2.8, 17.2, 8.5), (12.8, 4.1, 7.8, 9.1), (15.9, 7.2, 10.9, 12.2),
            (5.5, 8.2, 11.8, 14.5), (8.4, 11.6, 3.0, 17.0),
        ]
        return _render_aa_icon(size, bg, color, segs, stroke_r=0.82)
    if name == "dots":
        return _render_aa_icon(size, bg, color, [], dots=[(4.5, 10.0, 1.35), (10.0, 10.0, 1.35), (15.5, 10.0, 1.35)])
    if name == "search":
        return _render_aa_icon(size, bg, color, [(13.0, 13.0, 17.4, 17.4)], circles=[(8.6, 8.6, 5.4)], stroke_r=0.88)
    if name == "play":
        segs = [(6.2, 4.2, 15.8, 10.0), (15.8, 10.0, 6.2, 15.8), (6.2, 15.8, 6.2, 4.2)]
        return _render_aa_icon(size, bg, color, segs, stroke_r=0.95)
    if name == "send":
        segs = [
            (2.8, 9.6, 17.2, 3.2), (17.2, 3.2, 11.4, 17.2),
            (11.4, 17.2, 9.2, 11.4), (9.2, 11.4, 2.8, 9.6),
            (9.2, 11.4, 17.2, 3.2),
        ]
        return _render_aa_icon(size, bg, color, segs, stroke_r=0.82)
    return _render_aa_icon(size, bg, color, [])


class DesktopTaskWidget:
    CARD_PAGE_SIZE = 100

    def __init__(self, root: tk.Tk, cfg: Dict[str, Any], *, load_cached_tasks: bool = True):
        self.root = root
        self.cfg = cfg
        self.tasks: List[Dict[str, Any]] = load_cache() if load_cached_tasks else []
        self.users: List[Dict[str, Any]] = []
        self.departments: List[Dict[str, Any]] = []
        self.user_role: str = str(cfg.get("user_role") or "employee")
        self.user_department_id: Optional[int] = cfg.get("user_department_id")
        self.is_admin = False
        self.review_enabled = False
        self.theme: str = resolved_theme(cfg)
        self.density: str = cfg.get("density") if cfg.get("density") in DENSITIES else "comfortable"
        self.pal: Dict[str, Any] = THEMES[self.theme]
        self.dpi_scale: float = _dpi_scale(root)
        set_font_scale(root, self.dpi_scale)
        track_dpi(root)
        root._dpi, root._on_dpi = self.dpi_scale, self._rescale
        self._size = self._arrival = None
        self._scale_sizes: Dict[Tuple[bool, float], Tuple[int, int]] = {}
        self.icons = {k: glyph(k, self.pal["muted"], self.pal["bg"], scale=self.dpi_scale) for k in ("tasks", "calendar", "table", "search", "pin", "dots", "chat", "alpha")}
        self.accent = system_color(cfg)
        self.ink = contrast(self.accent)
        self.icons_active = {k: glyph(k, self.accent, self.pal["surface"], scale=self.dpi_scale) for k in ("tasks", "calendar", "table")}
        self.rings = {}
        self.summary_key = None
        self.selected_date = datetime.date.today()
        self.cal_year = self.selected_date.year
        self.cal_month = self.selected_date.month
        self.active_filter: Optional[Tuple[str, str]] = ("status", "all")
        self.current_tab = 0
        self.pin_mode = int(self.cfg.get("pin_mode", 0)) % 3
        self.wide = bool(cfg.get("wide"))
        self.query = tk.StringVar()
        self.sort_key, self.reverse = None, False
        self.geom_job = self.search_job = None
        # Earlier releases shipped 95% opacity by default. Do not import that as user intent.
        if "compact_alpha" not in cfg or (cfg.get("compact_alpha") == 5 and not cfg.get("ui63")):
            cfg["compact_alpha"] = 0
        cfg["ui63"] = True
        self.alpha_save = None
        cfg.setdefault("wide_alpha", 0)
        cfg.setdefault("hover_alpha", 5)
        cfg.setdefault("away_alpha", 40)
        cfg.setdefault("dynamic", False)
        self._modal_open = False
        self.pending = set()
        self.cards = {}
        self._card_page = 0
        self._card_page_context = None
        self._card_page_count = 1
        self.closing = False
        self._after_ids = set()
        self._net_queue: queue.Queue = queue.Queue()
        self.worker: Optional[SSEWorker] = None
        self.open_q_dialog: Optional[TaskQuestionsDialog] = None
        self._reminded_keys: set = set()

        self.root.title(APP_NAME)
        self._restore_geometry()
        self.root.configure(bg=self.pal["bg"])
        self.root.bind("<Configure>", self._resize_window)
        self.root.bind("<Control-MouseWheel>", self._wheel_alpha)
        self.root.bind("<F6>", lambda e: self._toggle_mode())
        self.root.bind("<Control-f>", lambda e: self._focus_search())
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        if os.path.exists(ICON_FILE):
            try:
                self.root.iconbitmap(ICON_FILE)
            except Exception:
                pass

        self._build_ui()
        self._setup_tray()
        self._apply_alpha()
        self._update_alpha()
        self._after(15000, self._check_accent)
        self._apply_pin_mode()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self._after(150, lambda: (
            apply_win11_round_corners(self.root),
            apply_win11_dark_titlebar(self.root, self.theme == "dark"),
            apply_win_window_icon(self.root, ICON_FILE),
        ))
        self._start_sync()
        self._after(150, self._poll_net_queue)
        self._after(1800000, self._schedule_deadline_check)
        self._after(6000, lambda: self._check_for_updates(silent=True))

    def _after(self, delay, callback):
        # A previous account must never run Tk callbacks on the reused root.
        if self.closing:
            return None
        def run():
            self._after_ids.discard(handle)
            if not self.closing:
                callback()
        handle = self.root.after(delay, run)
        self._after_ids.add(handle)
        return handle

    def _cancel_after(self, handle):
        if handle in self._after_ids:
            self._after_ids.discard(handle)
            self.root.after_cancel(handle)

    def _close_session_ui(self):
        self.closing = True
        self.root._on_dpi = None
        for handle in list(self._after_ids):
            self._cancel_after(handle)
        for sequence in ("<Configure>", "<Control-MouseWheel>", "<F6>", "<Control-f>", "<F10>"):
            self.root.unbind(sequence)
        if self.worker is not None:
            self.worker.stop()
            self.worker = None
        self.tray.stop()

    def _headers(self) -> Dict[str, str]:
        token = self.cfg.get("session_token", "")
        return {"Authorization": f"Bearer {token}"} if token else {}

    def _build_ui(self):
        self.container = tk.Frame(self.root, bg=self.pal["bg"], padx=16, pady=10)
        self.container.pack(fill="both", expand=True)
        self.header = header = tk.Frame(self.container, bg=BG, padx=2, pady=2)
        header.pack(fill="x")
        self.menu_icon = tk.PhotoImage(width=20, height=18)
        for y in (3, 8, 13):
            self.menu_icon.put("#253C51", to=(2, y, 18, y + 2))
        self.menu_btn = tk.Menubutton(header, text="Меню", image=self.menu_icon, takefocus=True,
                                      bg=BG, fg="#253C51", relief="flat", cursor="hand2", padx=4)
        self.menu_btn.pack(side="left")
        self.menu = tk.Menu(self.menu_btn, tearoff=False)
        self.menu_btn.configure(menu=self.menu)
        self.root.bind("<F10>", lambda e: self.menu.tk_popup(
            self.menu_btn.winfo_rootx(), self.menu_btn.winfo_rooty() + self.menu_btn.winfo_height()))
        self.brand_lbl = tk.Label(header, text=APP_NAME, font=("Segoe UI", 12, "bold"), fg=INK, bg=BG)
        self.brand_lbl.pack(side="left", padx=(6, 4))
        self._net_state = "connecting"
        self.net_dot = tk.Label(header, text="●", fg=self.pal[self._net_state], bg=BG, font=("Segoe UI", 8))
        self.net_dot.pack(side="left")
        for label, action in (("Внешний вид", self._appearance), ("Подключение", self._open_settings),
                              ("Импорт Word", self._import_word_file), ("Отчёт (Word / CSV)…", self._open_report_dialog),
                              ("Архив задач…", self._open_archive_dialog), ("Резервная копия…", self._download_backup),
                              ("Проверить обновления…", lambda: self._check_for_updates(silent=False))):
            self.menu.add_command(label=label, command=action)
        self.menu.add_command(label="Поиск   Ctrl+F", command=self._focus_search)
        self.menu.add_command(label="Закрепление окна", command=self._cycle_pin_mode)
        self.only_mine_var = tk.BooleanVar(value=bool(self.cfg.get("only_mine", True)))
        self.menu.add_checkbutton(label="Только мои задачи", variable=self.only_mine_var,
                                  command=self._on_scope_toggled)
        self.notify_var = tk.BooleanVar(value=bool(self.cfg.get("notifications_enabled", True)))
        self.menu.add_checkbutton(label="Уведомления в трее", variable=self.notify_var,
                                  command=self._on_notify_toggled)
        self.sound_var = tk.BooleanVar(value=bool(self.cfg.get("notification_sound", True)))
        self.menu.add_checkbutton(label="Звук уведомлений", variable=self.sound_var,
                                  command=self._on_notify_toggled)
        self.filters = tk.Menu(self.menu, tearoff=False)
        for label, key in (("Все", "all"), ("Активные", "active"), ("В работе", "progress"), ("На проверке", "review"),
                           ("Просроченные", "overdue"), ("Непрочитанные", "unread"), ("С вопросами", "with_questions"), ("Выполненные", "done")):
            self.filters.add_command(label=label, command=lambda k=key: self._apply_filter("status", k))
        self.menu.add_cascade(label="Фильтры", menu=self.filters)
        self.menu.add_separator()
        self.menu.add_command(label="Сменить пользователя…", command=self._switch_user)
        self.menu.add_command(label="Выход", command=self._quit_app)
        self.header_btns = []
        for name, cmd in (("dots", self._show_filters), ("search", self._focus_search), ("pin", self._cycle_pin_mode)):
            btn = tk.Button(header, image=self.icons[name], command=cmd, bg=BG, relief="flat",
                            activebackground="#E2E8F0", cursor="hand2", bd=0, highlightthickness=0)
            btn.pack(side="right", padx=6)
            self.header_btns.append((name, btn))
            if name == "dots":
                self.more = btn
        self._theme_icon = glyph("moon" if self.theme == "light" else "sun", self.pal["icon"], self.pal["bg"], scale=self.dpi_scale)
        self.theme_btn = tk.Button(header, image=self._theme_icon, command=self._toggle_theme,
                                   bg=BG, fg=INK, activebackground="#E2E8F0", font=("Segoe UI", 11),
                                   relief="flat", cursor="hand2", bd=0, highlightthickness=0, padx=4)
        self.theme_btn.pack(side="right", padx=(2, 4))
        _attach_tooltip(self.theme_btn, "Переключить тему", self.pal)
        self.user_lbl = tk.Label(header, bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w", width=1)
        self.user_lbl.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.heading_bar = heading = tk.Frame(self.container, bg=BG)
        heading.pack(fill="x", pady=(8, 6))
        self.section = tk.Label(heading, bg=BG, fg=INK, font=("Segoe UI", 18, "bold"))
        self.section.pack(side="left")
        self.header_title = tk.Label(heading, bg=BG, fg=MUTED, font=("Segoe UI", 10))
        self.header_title.pack(side="right", anchor="s", pady=(0, 3))
        self.summary = tk.Frame(self.container, bg=BG)
        self.summary.pack(fill="x", pady=(0, 6))

        self.status_lbl = tk.Label(self.container, text="Подключение...", bg=BG, fg=self.pal["muted"], font=("Segoe UI", 9))
        self.status_lbl.pack(side="bottom", fill="x", pady=(2, 0))

        self.nav_outer, self.nav_bottom = rounded_panel(self.container, BG, padding=(12, 6), radius=24,
                                                        border="#FFFFFF", outer_edge="#E2E8F0")
        nav, bottom = self.nav_outer, self.nav_bottom
        nav.pack(side="bottom", fill="x", pady=(6, 1))
        self.fab = CircleFab(bottom, self._open_add_dialog, self.accent, self.ink, size=int(round(48 * self.dpi_scale)))
        self.fab.pack(side="right", padx=(6, 0))
        self.nav_keys = ("tasks", "calendar", "table")
        self.nav = []
        for index, (key, label) in enumerate((("tasks", "Задачи"), ("calendar", "Календарь"), ("table", "Таблица"))):
            button = tk.Button(bottom, text=label, image=self.icons[key], compound="top", bg="white",
                               activebackground="#F1F5F9", font=("Segoe UI", 8, "bold"), relief="flat",
                               bd=0, highlightthickness=0, pady=2, cursor="hand2",
                               command=lambda i=index: self._navigate(i))
            button.pack(side="left", expand=True, fill="x")
            self.nav.append(button)
        self.mode_btn = self.nav[2]

        self.alpha_strip = strip = tk.Frame(self.container, bg=BG, padx=4, pady=3)
        strip.pack(side="bottom", fill="x")
        self.alpha_icon_lbl = tk.Label(strip, image=self.icons["alpha"], bg=BG)
        self.alpha_icon_lbl.pack(side="left", padx=(0, 6))
        self.alpha_text = tk.Label(strip, text="Прозрачность", font=("Segoe UI", 9), bg=BG, fg=MUTED)
        self.alpha_text.pack(side="left")
        self.alpha_value = tk.Label(strip, width=4, anchor="e", bg=BG, fg=INK, font=("Segoe UI", 9, "bold"))
        self.alpha_value.pack(side="right")
        self.alpha_var = tk.IntVar()
        self.slider = AlphaSlider(strip, variable=self.alpha_var, from_=0, to=80,
                                  color=self.accent, trough="#CBD5E1", command=self._manual_alpha)
        self.slider.pack(side="left", fill="x", expand=True, padx=8)

        self.body = tk.Frame(self.container, bg=BG)
        self.body.pack(fill="both", expand=True)

        self.pages: List[tk.Frame] = [
            self._build_tasks_page(),
            self._build_calendar_page(),
        ]

        self._update_user_label()
        self._apply_theme(initial=True)
        self._switch_tab(0)

    def _build_tasks_page(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=BG)
        self.search_bar = bar = tk.Frame(page, bg="white", padx=8, pady=6)
        self.search_lbl = tk.Label(bar, text="Поиск", bg="white", fg="#51677C", font=FONT_SMALL)
        self.search_lbl.pack(side="left")
        self.search_close_btn = tk.Button(bar, text="Закрыть", command=self._hide_search, font=FONT_SMALL, bg="white",
                                          fg="#33516A", relief="flat", bd=0)
        self.search_close_btn.pack(side="right")
        self.tools = tk.Frame(page,bg=BG)
        self.search = tk.Entry(bar, textvariable=self.query, font=FONT_SMALL, relief="flat", bg="#EFF3F7", width=12)
        self.search.pack(side="left", fill="x", expand=True, padx=7, ipady=4)
        self.query.trace_add("write", self._search_changed)
        self.search.bind("<Escape>", lambda e: self._apply_filter("status", "all"))
        self.filter_lbl = tk.Button(self.tools,bg=BG,fg="#2B4159",font=FONT_SMALL_BOLD,
                                    relief="flat",bd=0,anchor="w",cursor="hand2",
                                    command=lambda:self._apply_filter("status","all"))
        self.filter_lbl.pack(side="left",fill="x",expand=True)
        self.tasks_scroll = ScrollableFrame(page,bg=BG)
        self._build_table(page)
        self._pack_view()
        return page

    def _build_calendar_page(self) -> tk.Frame:
        page = tk.Frame(self.body, bg=BG)
        self.cal_box, self.cal_inner = rounded_panel(page, BG, padding=(10, 8), radius=14,
                                                     border="#FFFFFF", outer_edge="#E2E8F0")
        self.cal_box.pack(fill="both", expand=True)
        self.cal_scroll = ScrollableFrame(self.cal_inner, bg="#FFFFFF")
        self.cal_scroll.pack(fill="both", expand=True)
        return page

    def _hide_search(self):
        self.query.set("")
        self.search_bar.pack_forget()

    def _focus_search(self):
        self._switch_tab(0)
        self.search_bar.pack(before=self.table_box if self.wide else self.tasks_scroll,fill="x")
        self.search.focus_set()
        self.search.select_range(0, "end")

    def _search_changed(self, *_):
        if self.search_job:
            self._cancel_after(self.search_job)
        self.search_job = self._after(180, self._render_tasks)

    def _pack_view(self):
        self.tasks_scroll.pack_forget()
        self.table_box.pack_forget()
        view = self.table_box if self.wide else self.tasks_scroll
        view.pack(fill="both", expand=True)

    def _show_filters(self):
        self.filters.tk_popup(self.more.winfo_rootx(),self.more.winfo_rooty()+self.more.winfo_height())

    def _navigate(self,index):
        if index!=1 and self.wide != (index==2):
            self._toggle_mode()
        else:
            self._switch_tab(1 if index==1 else 0)

    def _toggle_mode(self):
        self._remember_geometry()
        if self.root.state() == "zoomed":
            self.root.state("normal")
        self.wide = not self.wide
        self.cfg["wide"] = self.wide
        self._restore_geometry()
        self._pack_view()
        self._switch_tab(0)
        self._apply_alpha()
        save_config(self.cfg)

    def _build_table(self, page):
        self.table_box, self.table_inner = rounded_panel(page, BG, padding=(11, 8), radius=14,
                                                         border="#FFFFFF", outer_edge="#E2E8F0")
        inner = self.table_inner
        self.table_actions = actions = tk.Frame(inner, bg="white")
        actions.pack(fill="x", pady=(0, 6))
        commands = (("Обсуждение", "chat"), ("Статус", "state"), ("Удалить", "delete"))
        context = tk.Menu(actions, tearoff=False)
        self.table_action_btns = []
        for title, action in commands:
            def run(a=action):
                self._row_action(a)
            b = tk.Button(actions, text=title, command=run, relief="flat", bg="#F1F5F9",
                          fg=INK, activebackground="#E2E8F0", font=FONT_SMALL, padx=10, pady=2, cursor="hand2")
            b.pack(side="left", padx=2)
            self.table_action_btns.append(b)
            context.add_command(label=title, command=run)
        self.columns = {"title":"Поручение", "assignee":"Исполнитель", "date":"Срок",
                        "status":"Состояние", "project":"Группа", "chat":"Чат", "tag":"Тег"}
        style = ttk.Style()
        style.configure("Tasks.Treeview", rowheight=36, font=FONT_SMALL, foreground=INK, background="white")
        style.configure("Tasks.Treeview.Heading", font=FONT_SMALL_BOLD)
        style.map("Tasks.Treeview", background=[("selected", self.accent)], foreground=[("selected", self.ink)])
        self._table_rows = {}
        self.table = tree = ttk.Treeview(inner, columns=tuple(self.columns), show="headings",
                                         selectmode="browse", style="Tasks.Treeview")
        for key, width in zip(self.columns, (265, 154, 108, 130, 148, 58, 110)):
            tree.heading(key, text=self.columns[key], anchor="w", command=lambda k=key: self._sort(k))
            tree.column(key, width=self.cfg.get("widths", {}).get(key, width), minwidth=50, stretch=key=="title")
        tree.tag_configure("odd", background="#F8FAFC")
        tree.tag_configure("even", background="#FFFFFF")
        tree.tag_configure("over", foreground="#E11D48")
        tree.tag_configure("done", foreground="#059669")
        self.table_picker = picker = tk.Menubutton(actions, text="Столбцы ▾", bg="white", font=FONT_SMALL_BOLD, cursor="hand2")
        picker.pack(side="right")
        dropdown = tk.Menu(picker, tearoff=False)
        picker.configure(menu=dropdown)
        self.visible = {}
        for key in list(self.columns)[1:]:
            self.visible[key] = tk.BooleanVar(value=key not in self.cfg.get("hidden", ["tag"]))
            dropdown.add_checkbutton(label=self.columns[key], variable=self.visible[key], command=self._columns)
        self._columns()
        def popup(e):
            row = tree.identify_row(e.y)
            if row:
                tree.selection_set(row)
                context.tk_popup(e.x_root, e.y_root)
        tree.bind("<Button-3>", popup)
        tree.bind("<Double-1>", lambda e: self._row_action("chat") if tree.identify_row(e.y) else None)
        tree.bind("<Return>", lambda e: self._row_action("chat"))
        tree.bind("<space>", lambda e: self._row_action("toggle"))
        tree.bind("<ButtonRelease-1>", lambda e: self.root.after_idle(self._widths)
                  if tree.identify_region(e.x, e.y) in ("separator", "heading") else None)
        for direction, side, fill in (("horizontal","bottom","x"), ("vertical","right","y")):
            bar = ttk.Scrollbar(inner, orient=direction, command=getattr(tree, fill+"view"))
            bar.pack(side=side, fill=fill)
            tree.configure(**{fill+"scrollcommand": bar.set})
        tree.pack(fill="both", expand=True)

    def _widths(self):
        self.cfg["widths"] = {k:self.table.column(k, "width") for k in self.columns}
        save_config(self.cfg)

    def _columns(self):
        self.cfg["hidden"] = [k for k, v in self.visible.items() if not v.get()]
        self.table.configure(displaycolumns=[k for k in self.columns if k not in self.cfg["hidden"]])
        save_config(self.cfg)

    def _sort(self, key):
        self.reverse = self.sort_key == key and not self.reverse
        self.sort_key = key
        for k, title in self.columns.items():
            self.table.heading(k, text=title + ((" ▼" if self.reverse else " ▲") if k==key else ""))
        self._render_tasks()

    def _fill_table(self, items):
        tree = self.table
        selected = tree.selection()
        offset = tree.yview()[0]
        key = self.sort_key
        if key:
            def sort_value(t):
                if key == "chat":
                    return len(t.get("questions") or [])
                return task_state(t)[0] if key == "status" else str(t.get(key, "")).casefold()
            items.sort(key=sort_value, reverse=self.reverse)
        previous = self._table_rows
        rows = {}
        for n, t in enumerate(items):
            status = task_state(t)[0]
            tags = ["odd" if n%2 else "even"]
            if t.get("done"):
                tags.append("done")
            elif status == "Просрочено":
                tags.append("over")
            q_cnt = len(t.get("questions") or [])
            unread_cnt = int(t.get("unread_count") or 0)
            chat_cell = f"{q_cnt} (+{unread_cnt})" if unread_cnt else str(q_cnt)
            fields = [t.get("title"), t.get("assignee"), ".".join(reversed(t.get("date","").split("-"))),
                      status, t.get("project"), chat_cell, t.get("tag")]
            tid = t["id"]
            rows[tid] = (fields, tags)
            if previous.get(tid) == rows[tid]:
                continue
            values = [safe_tk_text(v or "") for v in fields]
            if tid in previous:
                tree.item(tid, values=values, tags=tags)
            else:
                tree.insert("", "end", iid=tid, values=values, tags=tags)
        removed = previous.keys() - rows.keys()
        if removed:
            tree.delete(*removed)
        if tuple(rows) != tuple(previous):
            tree.set_children("", *rows)
        self._table_rows = rows
        if selected and selected[0] in rows and tree.selection() != selected:
            tree.selection_set(selected[0])
            tree.focus(selected[0])
        tree.yview_moveto(offset)

    def _row_action(self, action):
        selected = self.table.selection()
        if not selected:
            self.status_lbl.configure(text="Выберите поручение в таблице")
            return
        tid = selected[0]
        task = next((t for t in self.tasks if t["id"] == tid), None)
        if not task or tid in self.pending:
            return
        if action == "chat":
            self._open_questions(tid)
        elif action == "toggle":
            self._primary(task)
        elif action == "state":
            self._task_menu(task, self.table)
        elif action == "delete":
            self._delete_task(tid)

    def _setup_tray(self):
        self.tray = WindowsTrayIcon(
            tooltip=APP_NAME,
            on_toggle=lambda: self._net_queue.put(("action", self.show_window)),
            on_word=lambda: self._net_queue.put(("action", self._import_word_file)),
            on_settings=lambda: self._net_queue.put(("action", self._open_settings)),
            on_quit=lambda: self._net_queue.put(("action", self._quit_app)),
        )
        self.tray.start()

    def show_window(self):
        if self.root.state() in ("withdrawn", "iconic"):
            self.root.deiconify()
        target = self.root.grab_current() or self.root
        target.lift()
        target.focus_force()

    def hide_to_tray(self):
        if self.tray.ready.is_set():
            self.root.withdraw()
        else:
            self.root.iconify()

    def _restore_geometry(self):
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        minimum, min_h = self._min_size()
        self.root.minsize(minimum, min_h)
        w, h, x, y = self.cfg.get("table_rect" if self.wide else "widget_rect",
                                 [1100 if self.wide else 472, 860, 55, 40])
        w, h = max(minimum, min(w, sw-24)), max(420, min(h, sh-95))
        x, y = max(0, min(x, sw-w-16)), max(0, min(y, sh-h-85))
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _resize_window(self, event):
        if event.widget is self.root:
            follow_dpi(self.root)
            if self.root.state() == "normal":
                self._size = (self.wide, self.root.winfo_width(), self.root.winfo_height())
            if self.geom_job:
                self._cancel_after(self.geom_job)
            self.geom_job = self._after(500, self._remember_geometry)

    def _rescale(self, scale):
        old, self.dpi_scale = self.dpi_scale, scale
        set_font_scale(self.root, scale)
        self.fab._size = round(48 * scale)
        if _mouse_down():
            self._apply_theme(initial=True)
            self._after(50, self._rebuild_after_drag)
        else:
            self._apply_theme()
        for win in self._open_windows():
            scale_dialog(win, _dpi_scale(win))
        arrival, self._arrival = self._arrival, None
        if self.root.state() != "normal" or not self._size or self._size[0] != self.wide:
            return
        _, w, h = self._size  # Still the size on the previous screen.

        def same(size):  # The frames of the screens differ by a few pixels.
            return size and abs(w - size[0]) < 24 and abs(h - size[1]) < 24
        back = self._scale_sizes.get((self.wide, scale))
        if same(arrival):  # Not resized by the user on that screen.
            self._scale_sizes[self.wide, old] = arrival
            w, h = back or (round(w * scale / old), round(h * scale / old))
        elif same(back):  # Windows cancelled the drag and has already restored the size.
            w, h = back
        else:
            self._scale_sizes[self.wide, old] = w, h
            w, h = round(w * scale / old), round(h * scale / old)
        min_w, min_h = self._min_size()
        self.root.minsize(min_w, min_h)
        w = max(min_w, min(w, self.root.winfo_screenwidth() - 24))
        h = max(min_h, min(h, self.root.winfo_screenheight() - 95))
        self._arrival = w, h
        self.root.geometry(f"{w}x{h}")

    def _rebuild_after_drag(self):
        # Destroying the task cards makes Windows cancel a drag in progress, so they wait for the button.
        if _mouse_down():
            self._after(50, self._rebuild_after_drag)
        else:
            self._apply_theme()

    def _open_windows(self):
        found, queue_ = [], [self.root]
        while queue_:
            for child in queue_.pop().winfo_children():
                queue_.append(child)
                if isinstance(child, tk.Toplevel) and not child.wm_overrideredirect():
                    found.append(child)
        return found

    def _min_size(self):
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        return min(sw-24, 720 if self.wide else 440), min(520, sh-95)

    def _remember_geometry(self):
        w = self.root
        if w.state() == "normal" and w.winfo_width() > 100:
            self.cfg["table_rect" if self.wide else "widget_rect"] = [
                w.winfo_width(), w.winfo_height(), w.winfo_x(), w.winfo_y()]
            save_config(self.cfg)

    def _alpha_key(self):
        if self.cfg["dynamic"]:
            x, y = self.root.winfo_pointerxy()
            inside = (0 <= x-self.root.winfo_rootx() < self.root.winfo_width() and
                      0 <= y-self.root.winfo_rooty() < self.root.winfo_height())
            return "hover_alpha" if inside else "away_alpha"
        return "wide_alpha" if self.wide else "compact_alpha"

    def _apply_alpha(self, key=None):
        value = max(0, min(80, int(self.cfg[key or self._alpha_key()])))
        self.alpha_value.configure(text=f"{value}%")
        self.alpha_text.configure(text="Прозрачность · авто" if self.cfg["dynamic"] else "Прозрачность")
        self.slider.sync(value)
        if getattr(self, "_last_alpha", None) != value:
            self.root.attributes("-alpha", 1 - value/100)
            self._last_alpha = value

    def _update_alpha(self):
        if not self._modal_open and self.cfg["dynamic"]:
            self._apply_alpha()
        self._after(180, self._update_alpha)

    def _manual_alpha(self, raw):
        self.cfg["dynamic"] = False
        self.cfg["wide_alpha" if self.wide else "compact_alpha"] = int(float(raw))
        self._apply_alpha()
        if self.alpha_save:
            self._cancel_after(self.alpha_save)
        self.alpha_save = self._after(300, lambda: save_config(self.cfg))

    def _wheel_alpha(self, event):
        key = self._alpha_key()
        self.cfg[key] = max(0, min(80, self.cfg[key] + (-5 if event.delta > 0 else 5)))
        self._apply_alpha()
        save_config(self.cfg)
        return "break"

    def _check_accent(self):
        if self.cfg.get("theme") == "system" and resolved_theme(self.cfg) != self.theme:
            self._apply_theme()
        self._paint_accent()
        self._after(15000, self._check_accent)

    def _paint_accent(self):
        accent = system_color(self.cfg)
        if self.accent == accent:
            return
        old_accent = self.accent
        self.accent, self.ink = accent, contrast(accent)
        self.icons_active = {k: glyph(k, readable_accent(accent, self.pal["surface"]), self.pal["surface"], scale=self.dpi_scale) for k in self.nav_keys}
        self.slider.set_color(accent)
        self.fab.set_colors(accent, self.ink)
        self._update_nav_style()
        ttk.Style().map("Tasks.Treeview", background=[("selected", accent)], foreground=[("selected", self.ink)])
        if self.current_tab:
            self._render_calendar()
        configure_ttk_theme(self.root, self.pal, self.accent)
        theme_controls(self.root, self.pal, self.accent, include_toplevels=False)
        self._recolor_open_windows(self.pal, old_accent)

    def _toggle_theme(self):
        self.theme = "dark" if self.theme == "light" else "light"
        self.cfg["theme"] = self.theme
        save_config(self.cfg)
        self._apply_theme()

    def _apply_theme(self, initial: bool = False):
        old = self.pal
        self.theme = resolved_theme(self.cfg)
        self.density = self.cfg.get("density") if self.cfg.get("density") in DENSITIES else "comfortable"
        p = self.pal = THEMES[self.theme]
        dens = DENSITIES[self.density]
        bg, surf, alt, hov, brd, ink, muted = (
            p["bg"], p["surface"], p["surface_alt"], p["hover"], p["border"], p["ink"], p["muted"]
        )

        # Rebuild icons for current background/surface at native DPI
        self.icons = {k: glyph(k, muted, bg if k in ("search", "pin", "dots", "alpha") else surf, scale=self.dpi_scale)
                      for k in ("tasks", "calendar", "table", "search", "pin", "dots", "chat", "alpha")}
        self.icons_active = {k: glyph(k, readable_accent(self.accent, surf), surf, scale=self.dpi_scale) for k in self.nav_keys}
        if not initial:
            self.rings.clear()  # Otherwise the cards stay for now and still show these images.

        # Update hamburger icon color (anti-aliased at native DPI)
        self.menu_icon = glyph("menu", p["icon"], bg, scale=self.dpi_scale)
        self.menu_btn.configure(image=self.menu_icon, bg=bg, fg=p["icon"], activebackground=hov)

        # Root & shell frames
        for w in (self.root, self.container, self.header, self.heading_bar, self.summary, self.body,
                  self.alpha_strip, self.tools, *self.pages):
            w.configure(bg=bg)
        for lbl, fg in ((self.brand_lbl, ink), (self.section, ink), (self.header_title, muted),
                        (self.user_lbl, muted), (self.status_lbl, muted), (self.alpha_text, muted),
                        (self.alpha_value, ink)):
            lbl.configure(bg=bg, fg=fg)
        self.net_dot.configure(bg=bg, fg=p[self._net_state])
        self.alpha_icon_lbl.configure(bg=bg, image=self.icons["alpha"])
        self.filter_lbl.configure(bg=bg, fg=ink, activebackground=hov)

        for name, btn in self.header_btns:
            btn.configure(image=self.icons[name], bg=bg, activebackground=hov)
        self._theme_icon = glyph("moon" if self.theme == "light" else "sun", p["icon"], bg, scale=self.dpi_scale)
        self.theme_btn.configure(image=self._theme_icon, bg=bg, fg=ink, activebackground=hov)

        # Search bar
        self.search_bar.configure(bg=surf)
        self.search_lbl.configure(bg=surf, fg=muted)
        self.search_close_btn.configure(bg=surf, fg=muted, activebackground=hov)
        self.search.configure(bg=alt, fg=ink, insertbackground=ink)

        # Scrollables
        self.tasks_scroll.configure(bg=bg)
        self.tasks_scroll.canvas.configure(bg=bg)
        self.tasks_scroll.inner.configure(bg=bg)
        self.cal_box.set_panel_colors(bg, surf, surf, brd)
        self.cal_scroll.configure(bg=surf)
        self.cal_scroll.canvas.configure(bg=surf)
        self.cal_scroll.inner.configure(bg=surf)

        # Table & Treeview
        self.table_box.set_panel_colors(bg, surf, surf, brd)
        self.table_actions.configure(bg=surf)
        for b in self.table_action_btns:
            b.configure(bg=hov, fg=ink, activebackground=brd)
        self.table_picker.configure(bg=surf, fg=ink, activebackground=hov)
        style = configure_ttk_theme(self.root, p, self.accent)
        style.configure(
            "Tasks.Treeview",
            rowheight=max(round(dens["row_h"] * self.dpi_scale),
                          int(self.root.tk.call("font", "metrics", FONT_SMALL, "-linespace")) + 8),
            font=FONT_SMALL,
            foreground=ink,
            background=surf,
            fieldbackground=surf,
            borderwidth=0,
            relief="flat",
        )
        style.layout("Tasks.Treeview", [("Tasks.Treeview.treearea", {"sticky": "nswe"})])
        style.configure(
            "Tasks.Treeview.Heading",
            font=FONT_SMALL_BOLD,
            background=alt,
            foreground=muted,
            relief="flat",
            borderwidth=0,
            padding=(8, 7),
        )
        style.map(
            "Tasks.Treeview.Heading",
            background=[("active", hov), ("pressed", brd)],
            foreground=[("active", ink)],
        )
        style.map("Tasks.Treeview", background=[("selected", self.accent)], foreground=[("selected", self.ink)])
        self.table.tag_configure("odd", background=alt)
        self.table.tag_configure("even", background=surf)
        self.table.tag_configure("over", foreground=p["over_fg"])
        self.table.tag_configure("done", foreground=p["done_fg"])

        # Bottom dock & slider
        self.nav_outer.set_panel_colors(bg, surf, surf, brd)
        self.fab.set_bg(surf)
        self.slider.set_theme(bg, p["trough"])
        self._update_nav_style()

        if not initial:
            self._recolor_open_windows(old)
            apply_win11_dark_titlebar(self.root, self.theme == "dark")
            # Force full rebuild of summary & cards with new palette/density
            self.summary_key = None
            for _, card in list(self.cards.values()):
                card.destroy()
            self.cards.clear()
            self._refresh_all()
        theme_controls(self.root, p, self.accent, include_toplevels=False)

    def _recolor_open_windows(self, old, old_accent=None):
        def visit(w):
            for child in w.winfo_children():
                if isinstance(child, tk.Toplevel):
                    recolor_dialog(child, old, self.pal, self.accent,
                                   old_accent=old_accent or self.accent)
                else:
                    visit(child)
        visit(self.root)

    def _finish_dialog_theme(self, win):
        apply_win11_dark_titlebar(win, self.theme == "dark")
        theme_controls(win, self.pal, self.accent)

    def _appearance(self):
        from tkinter import colorchooser
        p = self.pal
        surf, ink, muted, hov = p["surface"], p["ink"], p["muted"], p["hover"]
        win = tk.Toplevel(self.root, bg=surf)
        win.title("Внешний вид")
        win.transient(self.root)
        fixed_size(win)
        apply_win11_dark_titlebar(win, self.theme == "dark")
        self._modal_open = True
        form = tk.Frame(win, bg=surf, padx=20, pady=16)
        form.pack()

        keys = ("compact_alpha", "wide_alpha", "hover_alpha", "away_alpha")
        snapshot = {k: self.cfg.get(k) for k in keys + ("dynamic", "custom_color", "theme", "density")}

        # Theme & Density section
        tk.Label(form, text="Тема и плотность", font=FONT_HEADER, bg=surf, fg=ink).pack(anchor="w")
        theme_var = tk.StringVar(value=self.cfg.get("theme", self.theme))
        density_var = tk.StringVar(value=self.density)

        def on_style_change():
            self.cfg["theme"] = theme_var.get()
            self.cfg["density"] = density_var.get()
            self._apply_theme()

        t_row = tk.Frame(form, bg=surf)
        t_row.pack(fill="x", pady=(6, 4))
        tk.Label(t_row, text="Тема:", font=FONT_SMALL_BOLD, bg=surf, fg=muted, width=11, anchor="w").pack(side="left")
        for val, lbl in (("light", "Светлая"), ("dark", "Тёмная"), ("system", "Как в Windows")):
            tk.Radiobutton(t_row, text=lbl, value=val, variable=theme_var, command=on_style_change,
                           bg=surf, fg=ink, selectcolor=surf, activebackground=surf, activeforeground=ink,
                           font=FONT_SMALL, cursor="hand2").pack(side="left", padx=(0, 14))

        d_row = tk.Frame(form, bg=surf)
        d_row.pack(fill="x", pady=(0, 12))
        tk.Label(d_row, text="Карточки:", font=FONT_SMALL_BOLD, bg=surf, fg=muted, width=11, anchor="w").pack(side="left")
        for val, lbl in (("compact", "Компактные"), ("comfortable", "Обычные"), ("spacious", "Крупные")):
            tk.Radiobutton(d_row, text=lbl, value=val, variable=density_var, command=on_style_change,
                           bg=surf, fg=ink, selectcolor=surf, activebackground=surf, activeforeground=ink,
                           font=FONT_SMALL, cursor="hand2").pack(side="left", padx=(0, 14))

        tk.Label(form, text="Прозрачность, %", font=FONT_HEADER, bg=surf, fg=ink).pack(anchor="w")
        tk.Label(form, text="0% — непрозрачно. Ползунок показывает результат на главном окне.",
                 font=FONT_SMALL, bg=surf, fg=muted, wraplength=368, justify="left").pack(anchor="w")
        dynamic = tk.BooleanVar(value=self.cfg["dynamic"])
        def preview(k, v):
            self.cfg[k] = int(v)
            self._apply_alpha(k)
        for k, name in zip(keys, ("Виджет", "Таблица", "При наведении", "Вне окна")):
            if k == "hover_alpha":
                tk.Checkbutton(form, text="Динамический режим вместо фиксированных значений",
                               variable=dynamic, bg=surf, fg=ink, selectcolor=surf, activebackground=surf,
                               activeforeground=ink, font=FONT_SMALL).pack(anchor="w", pady=(10, 0))
            row = tk.Frame(form, bg=surf)
            row.pack(fill="x")
            tk.Label(row, text=name, font=FONT_SMALL, bg=surf, fg=ink).pack(side="left")
            slider = tk.Scale(row, from_=0, to=80, orient="horizontal", length=210,
                              bg=surf, fg=ink, troughcolor=p["trough"], highlightthickness=0, bd=0, font=FONT_SMALL)
            slider.set(self.cfg[k])
            slider.configure(command=lambda v, key=k: preview(key, v))
            slider.pack(side="right")
        def color(custom):
            if custom:
                value = colorchooser.askcolor(self.accent, parent=win)[1]
                if not value:
                    return
            else:
                value = None
            self.cfg["custom_color"] = value
            self._paint_accent()
        def finish(ok):
            if ok:
                self.cfg["dynamic"] = dynamic.get()
                self.cfg["theme"] = theme_var.get()
                self.cfg["density"] = density_var.get()
            else:
                self.cfg.update(snapshot)
            self._apply_theme()
            self._paint_accent()
            self._apply_alpha()
            save_config(self.cfg)
            win.destroy()
        for buttons in ((("Цвет Windows", lambda: color(False)), ("Выбрать цвет…", lambda: color(True))),
                        (("Отмена", lambda: finish(False)), ("Применить", lambda: finish(True)))):
            row = tk.Frame(form, bg=surf)
            row.pack(fill="x", pady=(12, 0))
            for label, cmd in buttons:
                is_ok = label == "Применить"
                tk.Button(row, text=label, command=cmd,
                          bg=self.accent if is_ok else hov,
                          fg=self.ink if is_ok else ink,
                          relief="flat", font=FONT_SMALL_BOLD,
                          padx=10, pady=7, cursor="hand2").pack(side="left", expand=True, fill="x", padx=3)
        win.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        win.grab_set()
        try:
            self._finish_dialog_theme(win)
            self.root.wait_window(win)
        finally:
            self._modal_open = False

    def _cycle_pin_mode(self):
        self.pin_mode = (self.pin_mode + 1) % 3
        self.cfg["pin_mode"] = self.pin_mode
        save_config(self.cfg)
        self._apply_pin_mode()
        if self.pin_mode == 2:
            send_window_to_bottom(self.root)

    def _apply_pin_mode(self):
        self.root.attributes("-topmost", self.pin_mode == 1)
        self.status_lbl.configure(text=("Обычное окно", "Поверх окон", "На рабочем столе")[self.pin_mode])

    def _start_sync(self):
        self.awaiting_sync = True
        if self.worker is not None:
            self.worker.stop()
        self._sync_queue = queue.Queue()
        self.worker = SSEWorker(
            self.cfg["server_url"],
            self.cfg.get("session_token", ""),
            self.cfg.get("user_full_name") or self.cfg.get("user_login", ""),
            bool(self.cfg.get("only_mine", True)),
            self._sync_queue,
        )
        self.worker.start()
        self._fetch_users_async()

    def _fetch_users_async(self):
        if not self.cfg.get("session_token"):
            return
        base = self.cfg["server_url"].rstrip("/")
        hdrs = self._headers()

        def load():
            try:
                st_u, data_u = http_request("GET", base + "/api/users", hdrs, timeout=6)
                if st_u == 200 and isinstance(data_u, list):
                    self._net_queue.put(("result", lambda d=data_u: setattr(self, "users", d)))
            except Exception:
                pass
            try:
                st_d, data_d = http_request("GET", base + "/api/departments", hdrs, timeout=6)
                if st_d == 200 and isinstance(data_d, list):
                    self._net_queue.put(("result", lambda d=data_d: setattr(self, "departments", d)))
            except Exception:
                pass

        threading.Thread(target=load, daemon=True).start()

    def _poll_net_queue(self):
        if self.closing:
            return
        self._after(75, self._poll_net_queue)
        if self.root.state() == "withdrawn" and not self.tray.ready.is_set():
            self.show_window()
        latest = None
        for _ in range(32):
            try:
                item = self._sync_queue.get_nowait()
            except queue.Empty:
                break
            if item[0] == "status":
                self._net_state = "online" if item[1] else "offline"
                self.net_dot.configure(fg=self.pal[self._net_state])
                self.status_lbl.configure(text=safe_tk_text(item[2]))
                if item[2] == SESSION_EXPIRED_TEXT:  # A hidden window would otherwise just stop updating.
                    self._send_notification("Порядок: требуется вход", "Сессия истекла. Войдите снова, чтобы получать поручения.")
            else:
                latest = item[1]
                latest.setdefault("workflow",False)
                self._notify_event(latest)
        if latest is not None:
            self._handle_sync_payload(latest)
        try:
            kind, callback = self._net_queue.get_nowait()
        except queue.Empty:
            return
        if kind == "action":
            self.show_window()
            if self._modal_open:
                return
        callback()

    def _handle_sync_payload(self, payload: Dict[str, Any]):
        self.awaiting_sync = False
        tasks = payload.get("tasks", [])
        user_info = payload.get("user")
        if isinstance(user_info, dict):
            self.user_role = str(user_info.get("role") or self.user_role)
            self.cfg["user_role"] = self.user_role
            if "department_id" in user_info:
                self.user_department_id = user_info.get("department_id")
                self.cfg["user_department_id"] = self.user_department_id
            if user_info.get("id") is not None:
                self.cfg["user_id"] = user_info["id"]
            if user_info.get("full_name"):
                self.cfg["user_full_name"] = user_info["full_name"]
        admin = bool(payload.get("is_admin", False))
        review = bool(payload.get("workflow", self.review_enabled))
        if tasks == self.tasks and admin == self.is_admin and self.review_enabled == review:
            return
        if admin != self.is_admin or review != self.review_enabled:
            for _, card in self.cards.values():
                card.destroy()
            self.cards.clear()
            self.active_filter = ("status","all")
        self.review_enabled = review
        self.menu.entryconfigure("Только мои задачи",state="disabled" if admin else "normal")
        self.tasks, self.is_admin = tasks, admin
        save_cache_async(tasks, expected_gen=get_cache_session_generation())
        self._update_user_label()
        canvas = self.cal_scroll.canvas if self.current_tab else (
            self.table if self.wide else self.tasks_scroll.canvas)
        position = canvas.yview()[0]
        self._refresh_all()
        canvas.update_idletasks()
        canvas.yview_moveto(position)
        self._check_deadline_reminders()

        if self.open_q_dialog is not None and self.open_q_dialog.winfo_exists():
            tid = self.open_q_dialog.task_id
            for t in self.tasks:
                if t["id"] == tid:
                    if int(t.get("unread_count") or 0) > 0:
                        self._mark_task_read(tid)
                    if self.open_q_dialog.last_task != t:
                        self.open_q_dialog.update_task(dict(t, unread_count=0))
                    break

    def _mark_task_read(self, task_id: str):
        changed = False
        for i, t in enumerate(self.tasks):
            if t["id"] == task_id and int(t.get("unread_count") or 0) > 0:
                self.tasks = list(self.tasks)
                self.tasks[i] = dict(t, unread_count=0)
                changed = True
                break
        if changed:
            self._summary()
            self._render_tasks()
        token = self.cfg.get("session_token")
        srv = (self.cfg.get("server_url") or "").rstrip("/")
        if not token or not srv:
            return
        url = f"{srv}/api/tasks/{task_id}/read"
        hdrs = self._headers()
        threading.Thread(
            target=lambda: http_request("POST", url, hdrs, timeout=5),
            daemon=True,
        ).start()

    def _on_notify_toggled(self):
        self.cfg["notifications_enabled"] = bool(self.notify_var.get())
        self.cfg["notification_sound"] = bool(self.sound_var.get())
        save_config(self.cfg)

    def _send_notification(self, title: str, text: str):
        if not self.cfg.get("notifications_enabled", True):
            return
        if hasattr(self, "tray") and self.tray:
            self.tray.notify(title, text)
        if self.cfg.get("notification_sound", True) and sys.platform == "win32":
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                pass

    def _schedule_deadline_check(self):
        if self.closing:
            return
        try:
            self._check_deadline_reminders()
        finally:
            if not self.closing:
                self._after(1800000, self._schedule_deadline_check)

    def _check_deadline_reminders(self):
        if not self.cfg.get("notifications_enabled", True) or not self.tasks:
            return
        today = datetime.date.today()
        today_iso = today.isoformat()
        tomorrow_iso = (today + datetime.timedelta(days=1)).isoformat()
        # Drop reminders from previous calendar days
        self._reminded_keys = {k for k in self._reminded_keys if k[0] == today_iso}

        my_id = self.cfg.get("user_id")
        overdue: List[Dict[str, Any]] = []
        due_today: List[Dict[str, Any]] = []
        due_tomorrow: List[Dict[str, Any]] = []
        for t in self.tasks:
            if t.get("done") or t.get("archived") or t.get("review"):
                continue
            d_str = str(t.get("date") or "")[:10]
            if not d_str or len(d_str) < 10:
                continue
            # For employees, remind on their own/co-assigned/personal tasks; for managers, remind on visible active tasks
            if not self.is_admin and my_id is not None:
                is_mine = (
                    t.get("assignee_id") == my_id
                    or my_id in (t.get("coassignee_ids") or ())
                    or t.get("owner_id") == my_id
                )
                if not is_mine:
                    continue
            bucket = None
            if d_str < today_iso:
                bucket = "overdue"
            elif d_str == today_iso:
                bucket = "today"
            elif d_str == tomorrow_iso:
                bucket = "tomorrow"
            if bucket is None:
                continue
            key = (today_iso, t.get("id", ""), bucket)
            if key in self._reminded_keys:
                continue
            self._reminded_keys.add(key)
            if bucket == "overdue":
                overdue.append(t)
            elif bucket == "today":
                due_today.append(t)
            else:
                due_tomorrow.append(t)

        if not (overdue or due_today or due_tomorrow):
            return
        parts: List[str] = []
        if overdue:
            parts.append(f"Просрочено: {len(overdue)}")
        if due_today:
            parts.append(f"Сегодня: {len(due_today)}")
        if due_tomorrow:
            parts.append(f"Завтра: {len(due_tomorrow)}")
        first = (overdue or due_today or due_tomorrow)[0]
        summary = " • ".join(parts)
        first_title = str(first.get("title") or "").strip()
        body = f"{summary} — {first_title}" if first_title else summary
        self._send_notification("Напоминание о сроках", body)

    def _notify_event(self, payload):
        ev = payload.get("event")
        if not isinstance(ev, dict):
            return
        kind = ev.get("kind")
        me = (self.cfg.get("user_full_name") or self.cfg.get("user_login", "")).strip().lower()
        author = str(ev.get("author", "") or "")
        title = str(ev.get("title", "") or "")
        if kind == "question_added" and author.strip().lower() != me:
            self._send_notification(f"Сообщение от {author}", str(ev.get("text", "") or ""))
        elif kind == "word_imported":
            self._send_notification("План работы обновлён", f"Добавлено задач: {ev.get('added', 0)}")
        elif kind == "plan_replaced":
            self._send_notification(
                "План обновлён",
                f"{ev.get('plan_name', 'План')} ({ev.get('period', '')}): +{ev.get('added', 0)}, в архив {ev.get('archived', 0)}",
            )
        elif kind == "task_assigned":
            dt = str(ev.get("date", "") or "")
            tail = f" (срок {dt})" if dt else ""
            self._send_notification("Новое поручение", f"{title}{tail}")
        elif kind == "direct_assigned":
            self._send_notification(
                "Прямое поручение сверху",
                f"{title} → {ev.get('assignee', '')}",
            )
        elif kind == "task_submitted":
            self._send_notification("Задача сдана на проверку", f"{author}: {title}")
        elif kind == "direct_submitted":
            self._send_notification("Сдано прямое поручение", f"{author}: {title}")
        elif kind == "task_stage1_approved":
            self._send_notification("Согласовано 1-м этапом", f"{author}: {title}")
        elif kind == "task_approved":
            self._send_notification("Задача принята", f"{author}: {title}")
        elif kind == "task_returned":
            rsn = str(ev.get("reason", "") or "")
            body = f"{title} — {rsn}" if rsn else title
            self._send_notification("Возвращено на доработку", body)
        elif kind == "task_reopened":
            self._send_notification("Задача открыта заново", f"{author}: {title}")
        elif kind == "reschedule_requested":
            self._send_notification(
                "Запрос переноса срока",
                f"{author}: {title} → {ev.get('new_date', '')}",
            )
        elif kind == "reschedule_approved":
            self._send_notification(
                "Перенос срока согласован",
                f"{title} → {ev.get('new_date', '')}",
            )
        elif kind == "reschedule_rejected":
            rsn = str(ev.get("reason", "") or "")
            body = f"{title} — {rsn}" if rsn else title
            self._send_notification("Перенос срока отклонён", body)
        elif kind == "client_update_available":
            ver = str(ev.get("version", "") or "")
            if ver and _parse_version(ver) > _parse_version(CLIENT_VERSION):
                # SSE is only a wake-up hint; never display an unsigned release.
                self._after(1500, lambda: self._check_for_updates(silent=True))

    def _on_scope_toggled(self):
        self.cfg["only_mine"] = self.only_mine_var.get()
        self.tasks_scroll.clear()
        self.cards.clear()
        self._refresh_all()
        save_config(self.cfg)
        self._start_sync()

    def _update_user_label(self):
        self.user_lbl.configure(text=safe_tk_text(self.cfg.get("user_login", "")))

    def _open_settings(self):
        if self.pending:
            self.status_lbl.configure(text="Дождитесь завершения сохранения")
            return
        self._modal_open = True
        try:
            dlg = LoginSettingsDialog(self.root, self.cfg)
            self.root.wait_window(dlg)
            settings = dlg.result
        finally:
            self._modal_open = False
        if settings:
            self._replace_session(settings)

    def _open_add_dialog(self):
        if "add" in self.pending:
            return
        self._modal_open = True
        try:
            projects = sorted({t.get("project", "План работы") for t in self.tasks} | {"План работы"})
            default_assignee = "" if self.is_admin else (self.cfg.get("user_full_name") or self.cfg.get("user_login", ""))
            dlg = AddTaskDialog(
                self.root,
                self.selected_date,
                default_assignee,
                projects,
                users=self.users,
                departments=self.departments,
                user_role=self.user_role,
                user_department_id=self.user_department_id,
                is_manager=self.is_admin,
                theme=self.theme,
                accent=self.accent,
                accent_ink=self.ink,
            )
            self.root.wait_window(dlg)
            if dlg.result:
                self._request("add", "POST", "/api/tasks", json_body=dlg.result)
        except Exception as exc:
            messagebox.showerror("Нет связи", str(exc), parent=self.root)
        finally:
            self._modal_open = False

    def _import_word_file(self):
        if "import" in self.pending:
            return
        self._modal_open = True
        try:
            path = filedialog.askopenfilename(
                parent=self.root,
                title="Выберите файл плана работы (Word)",
                filetypes=[("Документы Word", "*.docx")],
            )
            if not path:
                return
            self._open_word_import_dialog(path)
        except Exception as exc:
            messagebox.showerror("Нет связи с сервером", str(exc), parent=self.root)
        finally:
            self._modal_open = False

    def _open_word_import_dialog(self, docx_path: str):
        """Stage 1.4 & 3.4: Safe Word import dialog without destructive 'Yes/No' replace trap."""
        p = self.pal
        surf, alt, brd, ink, muted = p["surface"], p["surface_alt"], p["border"], p["ink"], p["muted"]
        win = tk.Toplevel(self.root, bg=surf)
        win.title("Импорт плана из Word (.docx)")
        fixed_size(win)
        win.transient(self.root)
        apply_win11_dark_titlebar(win, self.theme == "dark")
        win.grab_set()
        wrap = tk.Frame(win, bg=surf, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)

        fname = os.path.basename(docx_path)
        tk.Label(wrap, text=safe_tk_text(f"Файл: {fname}"), bg=surf, fg=ink, font=FONT_BOLD, anchor="w").pack(fill="x", pady=(0, 6))
        tk.Label(
            wrap,
            text="Выберите безопасный режим загрузки:\n"
                 "• «Добавить поручения» — добавляет только новые строки без удаления существующих задач.\n"
                 "• «Обновить план (предпросмотр)» — сравнивает документ с выбранным планом и показывает изменения до подтверждения.",
            bg=surf, fg=muted, font=FONT_SMALL, justify="left", wraplength=440,
        ).pack(anchor="w", pady=(0, 10))

        form = tk.Frame(wrap, bg=surf)
        form.pack(fill="x", pady=(0, 12))
        tk.Label(form, text="Период плана (ГГГГ-ММ, если нет в шапке):", bg=surf, fg=ink, font=FONT_SMALL).grid(row=0, column=0, sticky="w", pady=4)
        period_var = tk.StringVar(value="")
        tk.Entry(form, textvariable=period_var, width=12, font=FONT_SMALL, bg=alt, fg=ink, insertbackground=ink, relief="solid", bd=1).grid(row=0, column=1, sticky="w", padx=(8, 0), pady=4)

        tk.Label(form, text="Название плана (для обновления):", bg=surf, fg=ink, font=FONT_SMALL).grid(row=1, column=0, sticky="w", pady=4)
        plan_name_var = tk.StringVar(value=os.path.splitext(fname)[0][:60] or "План работы")
        tk.Entry(form, textvariable=plan_name_var, width=28, font=FONT_SMALL, bg=alt, fg=ink, insertbackground=ink, relief="solid", bd=1).grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=4)

        dept_map: Dict[str, Optional[int]] = {}
        if self.user_role in ("unit_head", "admin"):
            dept_map["Всё подразделение"] = None
            for d in self.departments:
                if d.get("name") and d.get("id") is not None:
                    dept_map[str(d["name"])] = int(d["id"])
        else:
            my_d = next((d for d in self.departments if d.get("id") == self.user_department_id), None)
            dept_map[str(my_d["name"]) if my_d else "Мой отдел"] = self.user_department_id
        dept_choices = list(dept_map.keys())
        dept_var = tk.StringVar(value=dept_choices[0])
        tk.Label(form, text="Подразделение / отдел:", bg=surf, fg=ink, font=FONT_SMALL).grid(row=2, column=0, sticky="w", pady=4)
        ttk.Combobox(form, textvariable=dept_var, values=dept_choices, state="readonly", width=26, font=FONT_SMALL).grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=4)

        def run_add_only():
            per = period_var.get().strip()
            win.destroy()
            q = {"replace": "false"}
            if per:
                q["period"] = per
            self._request("import", "POST", "/api/import-docx?" + urlencode(q), path=docx_path, timeout=20)

        def run_preview():
            per = period_var.get().strip()
            pname = plan_name_var.get().strip() or "План работы"
            did = dept_map.get(dept_var.get())
            win.destroy()
            self._run_plan_preview_async(docx_path, pname, per, did)

        btns = tk.Frame(wrap, bg=surf)
        btns.pack(fill="x", pady=(4, 0))
        tk.Button(btns, text="Отмена", bg=p["hover"], fg=ink, relief="flat", font=FONT_SMALL, padx=12, pady=6, cursor="hand2", command=win.destroy).pack(side="right", padx=(8, 0))
        tk.Button(btns, text="Обновить план (предпросмотр)…", bg=alt, fg=ink, relief="solid", bd=1, font=FONT_SMALL_BOLD, padx=12, pady=6, cursor="hand2", command=run_preview).pack(side="right", padx=(8, 0))
        tk.Button(btns, text="Добавить поручения", bg=self.accent, fg=contrast(self.accent), relief="flat", font=FONT_SMALL_BOLD, padx=14, pady=6, cursor="hand2", command=run_add_only).pack(side="right")
        self._finish_dialog_theme(win)

    def _run_plan_preview_async(self, docx_path: str, plan_name: str, period: str, dept_id: Optional[int]):
        q_params: Dict[str, str] = {"plan_name": plan_name}
        if period:
            q_params["period"] = period
        if dept_id is not None:
            q_params["department_id"] = str(dept_id)
        url = f"{self.cfg['server_url'].rstrip('/')}/api/import-docx/preview?{urlencode(q_params)}"
        headers = self._headers()
        headers["Content-Type"] = "application/octet-stream"
        self.status_lbl.configure(text="Анализ документа плана…")

        def work():
            try:
                with open(docx_path, "rb") as f:
                    raw = f.read()
                st, data = http_request("POST", url, headers, raw_body=raw, timeout=25)
            except Exception as exc:
                st, data = None, str(exc)

            def done():
                if st != 200 or not isinstance(data, dict):
                    self.status_lbl.configure(text="Предпросмотр отклонён")
                    detail = data.get("detail", data) if isinstance(data, dict) else data
                    errs = data.get("errors") if isinstance(data, dict) else None
                    extra = ""
                    if isinstance(errs, list) and len(errs) > 1:
                        lines = [f"• {e.get('reason', '')}" for e in errs[:6]]
                        extra = "\n\nПроблемы в строках:\n" + "\n".join(lines)
                    messagebox.showwarning("Ошибка разбора плана", safe_tk_text(str(detail) + extra), parent=self.root)
                    return
                self.status_lbl.configure(text="Предпросмотр плана готов")
                self._show_plan_preview_window(data)

            self._net_queue.put(("result", done))

        threading.Thread(target=work, daemon=True).start()

    def _show_plan_preview_window(self, preview: Dict[str, Any]):
        """Stage 3.4: Display plan name, department, period, counts, conflicts, and archivable IDs before confirm."""
        p = self.pal
        surf, alt, ink, muted = p["surface"], p["surface_alt"], p["ink"], p["muted"]
        win = tk.Toplevel(self.root, bg=surf)
        win.title("Предпросмотр обновления плана")
        win.geometry("620x520")
        win.transient(self.root)
        apply_win11_dark_titlebar(win, self.theme == "dark")
        win.grab_set()

        head = tk.Frame(win, bg=surf, padx=16, pady=12)
        head.pack(fill="x")
        tk.Label(
            head,
            text=safe_tk_text(f"План: «{preview.get('plan_name', '')}» • Период: {preview.get('period', '')} • {preview.get('department_name', '')}"),
            bg=surf, fg=ink, font=FONT_BOLD, anchor="w", wraplength=580, justify="left",
        ).pack(fill="x")

        cnts = preview.get("counts") or {}
        stats_txt = (
            f"Новых: {cnts.get('to_add', 0)}   |   "
            f"Без изменений: {cnts.get('unchanged', 0)}   |   "
            f"Обновление срока/реквизита: {cnts.get('to_update', 0)}\n"
            f"К мягкой архивации: {cnts.get('to_archive', 0)}   |   "
            f"Защищено (не трогать): {cnts.get('protected', 0)}   |   "
            f"Конфликтов: {cnts.get('conflicts', 0)}"
        )
        tk.Label(head, text=stats_txt, bg=alt, fg=ink, font=FONT_SMALL_BOLD, justify="left", anchor="w", padx=10, pady=8).pack(fill="x", pady=(8, 0))

        sc = ScrollableFrame(win, bg=alt)
        sc.pack(fill="both", expand=True, padx=16, pady=(6, 10))

        for w_msg in preview.get("warnings") or []:
            tk.Label(sc.inner, text=safe_tk_text("⚠ " + str(w_msg)), bg=p["pill_bg"]["На доработке"], fg=p["state_fg"]["На доработке"], font=FONT_SMALL, anchor="w", justify="left", wraplength=550, padx=8, pady=4).pack(fill="x", padx=6, pady=2)

        for c in preview.get("conflicts") or []:
            msg = f"Конфликт ({c.get('existing_task_id') or 'стр. ' + str(c.get('source_row', '?'))}): {c.get('title', '')} — {c.get('reason', '')}"
            tk.Label(sc.inner, text=safe_tk_text(msg), bg=p["pill_bg"]["Просрочено"], fg=p["state_fg"]["Просрочено"], font=FONT_SMALL_BOLD, anchor="w", justify="left", wraplength=550, padx=8, pady=5).pack(fill="x", padx=6, pady=3)

        to_arch = preview.get("to_archive") or []
        if to_arch:
            tk.Label(sc.inner, text=f"Поручения к мягкой архивации ({len(to_arch)}):", bg=alt, fg=ink, font=FONT_SMALL_BOLD, anchor="w", padx=6, pady=4).pack(fill="x")
            for a in to_arch:
                line = f"ID {str(a.get('id', ''))[:8]} • {a.get('date', '')} • {a.get('assignee') or 'Не назначен'} — {a.get('title', '')}"
                tk.Label(sc.inner, text=safe_tk_text(line), bg=surf, fg=ink, font=FONT_SMALL, anchor="w", justify="left", wraplength=550, padx=8, pady=4).pack(fill="x", padx=6, pady=2)
        elif not (preview.get("conflicts") or preview.get("warnings")):
            tk.Label(sc.inner, text="Архивируемых поручений и конфликтов нет.", bg=alt, fg=muted, font=FONT_SMALL, pady=20).pack(fill="x")

        btns = tk.Frame(win, bg=surf, padx=16, pady=10)
        btns.pack(fill="x")
        tk.Button(btns, text="Отмена", bg=p["hover"], fg=ink, relief="flat", font=FONT_SMALL, padx=14, pady=6, cursor="hand2", command=win.destroy).pack(side="right", padx=(8, 0))

        can_apply = bool(preview.get("can_apply"))

        def confirm_apply():
            if not can_apply:
                return
            apply_btn.configure(state="disabled", text="Применение…")
            url = f"{self.cfg['server_url'].rstrip('/')}/api/import-docx/apply"
            hdrs = self._headers()
            body = {"op_id": preview.get("op_id"), "file_sha256": preview.get("file_sha256")}

            def work():
                try:
                    st, res = http_request("POST", url, hdrs, json_body=body, timeout=30)
                except Exception as exc:
                    st, res = None, str(exc)

                def finished():
                    if st != 200 or not isinstance(res, dict):
                        if win.winfo_exists():
                            apply_btn.configure(state="normal", text="Подтвердить обновление плана")
                        detail = res.get("detail", res) if isinstance(res, dict) else res
                        messagebox.showwarning("Обновление плана остановлено", safe_tk_text(str(detail)), parent=win if win.winfo_exists() else self.root)
                        return
                    if win.winfo_exists():
                        win.destroy()
                    self.status_lbl.configure(text="План обновлён")
                    messagebox.showinfo(
                        "План обновлён",
                        f"План «{res.get('plan_name', '')}» ({res.get('period', '')}) обновлён:\n"
                        f"Добавлено: {res.get('added', 0)}\n"
                        f"Обновлено: {res.get('updated', 0)}\n"
                        f"В архив: {res.get('archived', 0)}\n"
                        f"Без изменений: {res.get('unchanged', 0)}",
                        parent=self.root,
                    )

                self._net_queue.put(("result", finished))

            threading.Thread(target=work, daemon=True).start()

        apply_btn = tk.Button(
            btns,
            text="Подтвердить обновление плана" if can_apply else "Применение заблокировано (есть конфликты)",
            bg=self.accent if can_apply else p["hover"],
            fg=contrast(self.accent) if can_apply else muted,
            state="normal" if can_apply else "disabled",
            relief="flat", font=FONT_SMALL_BOLD, padx=14, pady=6, cursor="hand2",
            command=confirm_apply,
        )
        apply_btn.pack(side="right")
        self._finish_dialog_theme(win)

    def _open_questions(self, task_id: str):
        task = next((t for t in self.tasks if t["id"] == task_id), None)
        if not task:
            return
        if int(task.get("unread_count") or 0) > 0:
            self._mark_task_read(task_id)
            task = dict(task, unread_count=0)
        self._modal_open = True
        dlg = TaskQuestionsDialog(
            self.root,
            task,
            self.cfg.get("user_full_name") or self.cfg.get("user_login", ""),
            self._send_question,
            on_upload=self._upload_attachment,
            on_download=self._download_attachment,
            on_delete_att=self._delete_attachment,
            on_archive=self._download_task_archive,
            on_history=self._open_task_history,
            on_action=self._action,
            on_reschedule=self._request_reschedule,
            on_reject_reschedule=self._reject_reschedule,
            on_save_ref=self._save_completion_ref,
            on_submit_ref=self._submit_with_ref,
            on_reassign=self._bind_assignee,
            can_review_fn=self._can_review_task,
            can_reassign_fn=self._can_reassign_task,
            is_admin=self.is_admin,
            theme=self.theme,
            accent=self.accent,
            accent_ink=self.ink,
        )
        self.open_q_dialog = dlg
        try:
            self.root.wait_window(dlg)
        finally:
            self.open_q_dialog = None
            self._modal_open = False

    def _upload_attachment(self, task_id: str, path: str, parent_win):
        if os.path.getsize(path) > 50 * 1024 * 1024:
            messagebox.showwarning("Файл слишком большой", "Максимальный размер файла — 50 МБ.", parent=parent_win)
            return
        filename = os.path.basename(path)
        url = f"{self.cfg['server_url'].rstrip('/')}/api/tasks/{task_id}/attachments"
        headers = self._headers()
        headers["X-Filename"] = quote(filename)
        headers["Content-Type"] = "application/octet-stream"
        self.status_lbl.configure(text="Загрузка файла…")

        def work():
            try:
                with open(path, "rb") as f:
                    raw = f.read()
                st, data = http_request("POST", url, headers, raw_body=raw, timeout=60)
            except Exception as exc:
                st, data = None, str(exc)

            def done():
                p = parent_win if parent_win.winfo_exists() else self.root
                if st not in (200, 201):
                    detail = data.get("detail", data) if isinstance(data, dict) else data
                    self.status_lbl.configure(text="Ошибка загрузки файла")
                    messagebox.showwarning("Не удалось прикрепить файл", safe_tk_text(str(detail)), parent=p)
                else:
                    self.status_lbl.configure(text="Файл прикреплён")

            self._net_queue.put(("result", done))

        threading.Thread(target=work, daemon=True).start()

    def _download_file_async(
        self,
        url: str,
        save_path: str,
        *,
        busy_status: str,
        ok_status: str,
        err_status: str,
        ok_title: str,
        ok_label: str,
        err_title: str,
        timeout: int = 60,
        parent_win=None,
    ):
        """Stage 4.4 & 7.2: Shared streaming file download with temporary .part write and byte-count check."""
        headers = self._headers()
        self.status_lbl.configure(text=busy_status)

        def work():
            st, err_detail = http_download_to_file(url, headers, save_path, timeout=timeout)

            def done():
                p = parent_win if (parent_win is not None and parent_win.winfo_exists()) else self.root
                if st == 200:
                    self.status_lbl.configure(text=ok_status)
                    messagebox.showinfo(ok_title, f"{ok_label}:\n{save_path}", parent=p)
                else:
                    self.status_lbl.configure(text=err_status)
                    msg = err_detail or f"Код ответа: {st}"
                    messagebox.showwarning(err_title, safe_tk_text(msg), parent=p)

            self._net_queue.put(("result", done))

        threading.Thread(target=work, daemon=True).start()

    def _download_attachment(self, att: Dict[str, Any], parent_win):
        save_path = filedialog.asksaveasfilename(
            parent=parent_win,
            title="Сохранить вложение",
            initialfile=att.get("original_name", "file"),
        )
        if not save_path:
            return
        url = f"{self.cfg['server_url'].rstrip('/')}/api/attachments/{att['id']}"
        self._download_file_async(
            url,
            save_path,
            busy_status="Скачивание файла…",
            ok_status="Файл сохранён",
            err_status="Ошибка скачивания",
            ok_title="Готово",
            ok_label="Файл сохранён",
            err_title="Ошибка скачивания",
            timeout=60,
            parent_win=parent_win,
        )

    def _delete_attachment(self, att: Dict[str, Any], parent_win):
        if not messagebox.askyesno("Удалить файл", f"Удалить вложение «{att.get('original_name', '')}»?", parent=parent_win):
            return
        url = f"{self.cfg['server_url'].rstrip('/')}/api/attachments/{att['id']}"
        headers = self._headers()

        def work():
            try:
                st, data = http_request("DELETE", url, headers, timeout=15)
            except Exception as exc:
                st, data = None, str(exc)

            def done():
                p = parent_win if parent_win.winfo_exists() else self.root
                if st != 200:
                    detail = data.get("detail", data) if isinstance(data, dict) else data
                    messagebox.showwarning("Ошибка удаления", safe_tk_text(str(detail)), parent=p)

            self._net_queue.put(("result", done))

        threading.Thread(target=work, daemon=True).start()

    def _download_task_archive(self, task: Dict[str, Any]):
        import re as _re
        safe_title = _re.sub(r'[<>:"/\\|?*]+', "_", str(task.get("title") or "task")).strip(". ")[:80] or "task"
        parent_win = self.open_q_dialog if (self.open_q_dialog and self.open_q_dialog.winfo_exists()) else self.root
        save_path = filedialog.asksaveasfilename(
            parent=parent_win,
            title="Сохранить архив задачи (.zip)",
            defaultextension=".zip",
            initialfile=f"{safe_title}.zip",
            filetypes=[("ZIP-архив", "*.zip")],
        )
        if not save_path:
            return
        url = f"{self.cfg['server_url'].rstrip('/')}/api/tasks/{task['id']}/archive"
        self._download_file_async(
            url,
            save_path,
            busy_status="Сборка архива задачи…",
            ok_status="Архив задачи сохранён",
            err_status="Ошибка создания архива",
            ok_title="Архив готов",
            ok_label="Архив задачи сохранён",
            err_title="Ошибка архива",
            timeout=60,
            parent_win=parent_win,
        )

    def _open_task_history(self, task: Dict[str, Any], parent_win):
        url = f"{self.cfg['server_url'].rstrip('/')}/api/tasks/{task['id']}/history"
        headers = self._headers()
        action_names = {
            "created": "Создана",
            "migrated": "Миграция из JSON",
            "imported": "Импорт Word",
            "start": "Взята в работу",
            "submit": "Сдана на проверку",
            "accept": "Принята",
            "return": "Возвращена на доработку",
            "reopen": "Открыта заново",
            "edited": "Изменена",
            "attachment_added": "Прикреплён файл",
            "attachment_deleted": "Удалён файл",
            "archived": "В архив",
            "restored": "Восстановлена",
            "reschedule_requested": "Запрос переноса срока",
            "reschedule_approved": "Перенос срока согласован",
            "reschedule_rejected": "Перенос срока отклонён",
            "plan_updated": "Обновлена по плану",
            "plan_bound": "Привязана к плану",
        }

        def work():
            try:
                st, data = http_request("GET", url, headers, timeout=10)
            except Exception as exc:
                st, data = None, str(exc)

            def show():
                p = parent_win if parent_win.winfo_exists() else self.root
                if st != 200 or not isinstance(data, list):
                    messagebox.showwarning("История", f"Не удалось загрузить историю ({st})", parent=p)
                    return
                pal = self.pal
                win = tk.Toplevel(p, bg=pal["surface"])
                win.title("История переходов")
                win.geometry("500x440")
                win.transient(p)
                tk.Label(win, text=safe_tk_text(task.get("title", "")), bg=pal["surface"], fg=pal["ink"],
                         font=FONT_BOLD, padx=14, pady=10, wraplength=460, justify="left", anchor="w").pack(fill="x")
                sc = ScrollableFrame(win, bg=pal["bg"])
                sc.pack(fill="both", expand=True, padx=14, pady=(0, 12))
                if not data:
                    tk.Label(sc.inner, text="Записей истории пока нет.", bg=pal["bg"], fg=pal["muted"], pady=24).pack(fill="x")
                for h in data:
                    box = tk.Frame(sc.inner, bg=pal["surface"], highlightbackground=pal["border"], highlightthickness=1, padx=10, pady=6)
                    box.pack(fill="x", padx=6, pady=3)
                    act = action_names.get(h.get("action", ""), h.get("action", ""))
                    head = f"{h.get('created_at', '')} • {h.get('actor_name', '')} — {act}"
                    tk.Label(box, text=safe_tk_text(head), bg=pal["surface"], fg=pal["ink"], font=FONT_SMALL_BOLD, anchor="w").pack(fill="x")
                    note = h.get("note", "")
                    if note:
                        tk.Label(box, text=safe_tk_text(note), bg=pal["surface"], fg=pal["muted"], font=FONT_SMALL,
                                 wraplength=430, justify="left", anchor="w").pack(fill="x", pady=(2, 0))

                self._finish_dialog_theme(win)

            self._net_queue.put(("result", show))

        threading.Thread(target=work, daemon=True).start()

    def _open_archive_dialog(self):
        url = f"{self.cfg['server_url'].rstrip('/')}/api/tasks?archived=only"
        headers = self._headers()

        def work():
            try:
                st, data = http_request("GET", url, headers, timeout=10)
            except Exception as exc:
                st, data = None, str(exc)

            def show():
                if st != 200 or not isinstance(data, list):
                    messagebox.showwarning("Архив задач", f"Не удалось загрузить архив ({st})", parent=self.root)
                    return
                pal = self.pal
                win = tk.Toplevel(self.root, bg=pal["surface"])
                win.title("Архив задач")
                win.geometry("540x460")
                win.transient(self.root)
                tk.Label(win, text=f"Архивные задачи ({len(data)})", bg=pal["surface"], fg=pal["ink"],
                         font=FONT_HEADER, padx=14, pady=10, anchor="w").pack(fill="x")
                sc = ScrollableFrame(win, bg=pal["bg"])
                sc.pack(fill="both", expand=True, padx=14, pady=(0, 12))
                if not data:
                    tk.Label(sc.inner, text="Архив пуст.", bg=pal["bg"], fg=pal["muted"], pady=30).pack(fill="x")
                for t in data:
                    row = tk.Frame(sc.inner, bg=pal["surface"], highlightbackground=pal["border"], highlightthickness=1, padx=10, pady=8)
                    row.pack(fill="x", padx=6, pady=4)
                    tk.Label(row, text=safe_tk_text(t.get("title", "")), bg=pal["surface"], fg=pal["ink"],
                             font=FONT_SMALL_BOLD, anchor="w").pack(fill="x")
                    meta = f"{t.get('assignee') or 'Не назначен'} • Срок: {t.get('date', '')} • В архиве: {t.get('archived_at', '')}"
                    tk.Label(row, text=safe_tk_text(meta), bg=pal["surface"], fg=pal["muted"], font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(2, 6))
                    btns = tk.Frame(row, bg=pal["surface"])
                    btns.pack(fill="x")

                    def restore_item(tid=t["id"], box=row):
                        self._request(tid, "PATCH", f"/api/tasks/{tid}", json_body={"action": "restore"})
                        box.destroy()

                    tk.Button(btns, text="Восстановить", bg=self.accent, fg=self.ink, relief="flat",
                              font=("Segoe UI", 8, "bold"), padx=10, pady=3, cursor="hand2",
                              command=restore_item).pack(side="left")
                    tk.Button(btns, text="Архив (.zip)", bg=pal["pill_bg"]["Новое"], fg=pal["state_fg"]["Новое"], relief="flat",
                              font=("Segoe UI", 8, "bold"), padx=10, pady=3, cursor="hand2",
                              command=lambda item=t: self._download_task_archive(item)).pack(side="left", padx=6)

                self._finish_dialog_theme(win)

            self._net_queue.put(("result", show))

        threading.Thread(target=work, daemon=True).start()

    def _save_completion_ref(self, task_id: str, ref_text: str):
        self._request(task_id, "PATCH", f"/api/tasks/{task_id}", json_body={"completion_ref": ref_text.strip()})

    def _submit_with_ref(self, task: Dict[str, Any], ref_text: str):
        if self.awaiting_sync:
            self.status_lbl.configure(text="Дождитесь подключения к серверу")
            return
        tid = task["id"]
        if tid in self.pending:
            return
        clean = ref_text.strip()
        if not task.get("is_personal") and not clean:
            self._action(task, "submit")
            return
        payload: Dict[str, Any] = {"action": "submit"}
        if clean:
            payload["completion_ref"] = clean
        self._request(tid, "PATCH", f"/api/tasks/{tid}", json_body=payload)

    def _open_report_dialog(self):
        if not self.is_admin:
            messagebox.showinfo("Отчёт", "Выгрузка сводного отчёта доступна только руководителю или администратору.", parent=self.root)
            return
        p = self.pal
        surf, alt, brd, ink, muted = p["surface"], p["surface_alt"], p["border"], p["ink"], p["muted"]
        win = tk.Toplevel(self.root, bg=surf)
        win.title("Экспорт отчёта")
        fixed_size(win)
        win.transient(self.root)
        apply_win11_dark_titlebar(win, self.theme == "dark")
        win.grab_set()
        wrap = tk.Frame(win, bg=surf, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)

        today = datetime.date.today()
        fmt_var = tk.StringVar(value="docx")
        month_choices = ["Все месяцы (с разбивкой)"] + [f"{MONTHS_RU[m]} ({m:02d})" for m in range(1, 13)]
        month_var = tk.StringVar(value=month_choices[today.month])
        year_var = tk.StringVar(value=str(today.year))
        from_var = tk.StringVar()
        to_var = tk.StringVar()
        arc_var = tk.BooleanVar(value=False)

        tk.Label(wrap, text="Формат файла:", bg=surf, fg=ink, font=FONT_SMALL_BOLD).pack(anchor="w")
        r_row = tk.Frame(wrap, bg=surf)
        r_row.pack(fill="x", pady=(4, 10))
        tk.Radiobutton(r_row, text="Word (.docx)", variable=fmt_var, value="docx", bg=surf, fg=ink, selectcolor=alt, font=FONT_SMALL).pack(side="left", padx=(0, 14))
        tk.Radiobutton(r_row, text="CSV (для Excel)", variable=fmt_var, value="csv", bg=surf, fg=ink, selectcolor=alt, font=FONT_SMALL).pack(side="left")

        tk.Label(wrap, text="Отчёт за месяц:", bg=surf, fg=ink, font=FONT_SMALL_BOLD).pack(anchor="w")
        m_row = tk.Frame(wrap, bg=surf)
        m_row.pack(fill="x", pady=(4, 10))
        ttk.Combobox(m_row, textvariable=month_var, values=month_choices, state="readonly", width=24, font=FONT_SMALL).pack(side="left", padx=(0, 8))
        tk.Entry(m_row, textvariable=year_var, width=6, font=FONT_SMALL, bg=alt, fg=ink, insertbackground=ink, relief="solid", bd=1).pack(side="left")

        tk.Label(wrap, text="Или произвольный период (ДД.ММ.ГГГГ, если выбрано «Все месяцы»):", bg=surf, fg=muted, font=("Segoe UI", 9)).pack(anchor="w")
        d_row = tk.Frame(wrap, bg=surf)
        d_row.pack(fill="x", pady=(4, 8))
        tk.Label(d_row, text="С:", bg=surf, fg=ink, font=FONT_SMALL).pack(side="left")
        tk.Entry(d_row, textvariable=from_var, width=12, font=FONT_SMALL, bg=alt, fg=ink, insertbackground=ink, relief="solid", bd=1).pack(side="left", padx=(4, 10))
        tk.Label(d_row, text="По:", bg=surf, fg=ink, font=FONT_SMALL).pack(side="left")
        tk.Entry(d_row, textvariable=to_var, width=12, font=FONT_SMALL, bg=alt, fg=ink, insertbackground=ink, relief="solid", bd=1).pack(side="left", padx=(4, 0))

        tk.Checkbutton(wrap, text="Включить архивные задачи", variable=arc_var, bg=surf, fg=ink, selectcolor=alt, font=FONT_SMALL).pack(anchor="w", pady=(2, 12))

        def _parse_opt(raw: str) -> Optional[str]:
            s = raw.strip()
            if not s:
                return ""
            for fmt_s in ("%d.%m.%Y", "%Y-%m-%d"):
                try:
                    return datetime.datetime.strptime(s, fmt_s).date().isoformat()
                except ValueError:
                    pass
            return None

        def run_export():
            m_idx = month_choices.index(month_var.get()) if month_var.get() in month_choices else 0
            month_param = ""
            df = ""
            dt = ""
            if m_idx > 0:
                yr = year_var.get().strip()
                if not (yr.isdigit() and len(yr) == 4):
                    messagebox.showwarning("Год", "Укажите год из 4 цифр (например 2026).", parent=win)
                    return
                month_param = f"{yr}-{m_idx:02d}"
            else:
                df = _parse_opt(from_var.get())
                dt = _parse_opt(to_var.get())
                if df is None or dt is None:
                    messagebox.showwarning("Дата", "Укажите дату в формате ДД.ММ.ГГГГ (или оставьте поле пустым).", parent=win)
                    return
            fmt = fmt_var.get()
            ext = ".docx" if fmt == "docx" else ".csv"
            ts = month_param or datetime.datetime.now().strftime("%Y%m%d_%H%M")
            save_path = filedialog.asksaveasfilename(
                parent=win,
                title="Сохранить отчёт",
                defaultextension=ext,
                initialfile=f"otchet_poryadok_{ts}{ext}",
                filetypes=[("Документ Word", "*.docx")] if fmt == "docx" else [("Таблица CSV", "*.csv")],
            )
            if not save_path:
                return
            win.destroy()
            q = urlencode({
                "format": fmt,
                "month": month_param,
                "date_from": df,
                "date_to": dt,
                "include_archived": "true" if arc_var.get() else "false",
            })
            url = f"{self.cfg['server_url'].rstrip('/')}/api/reports/export?{q}"
            self._download_file_async(
                url,
                save_path,
                busy_status="Формирование отчёта…",
                ok_status="Отчёт сохранён",
                err_status="Ошибка формирования отчёта",
                ok_title="Отчёт готов",
                ok_label="Отчёт сохранён",
                err_title="Ошибка выгрузки отчёта",
                timeout=60,
            )

        tk.Button(wrap, text="Выгрузить", bg=self.accent, fg=self.ink, relief="flat",
                  font=FONT_SMALL_BOLD, padx=14, pady=6, command=run_export, cursor="hand2").pack(side="right")
        self._finish_dialog_theme(win)

    def _check_for_updates(self, silent: bool = False):
        if getattr(self, "_update_checking", False) or not self.cfg.get("session_token"):
            return
        self._update_checking = True
        arch = _client_arch()
        url = f"{self.cfg['server_url'].rstrip('/')}/api/client/update?arch={arch}"
        headers = self._headers()

        def work():
            release = None
            err_msg = ""
            try:
                st, data = http_request("GET", url, headers, timeout=10)
                if st == 200 and isinstance(data, dict) and data.get("available"):
                    release = update_security.verify_info(data, os.path.join(BASE_DIR, update_security.PUBLIC_KEY_FILENAME), arch)
            except Exception as exc:
                st, data = 0, {}
                err_msg = str(exc)

            def done():
                self._update_checking = False
                if err_msg:
                    if not silent:
                        messagebox.showwarning("Обновление", err_msg, parent=self.root)
                    return
                if st != 200 or not isinstance(data, dict):
                    if not silent:
                        messagebox.showwarning("Обновление", "Не удалось проверить обновления на сервере.", parent=self.root)
                    return
                srv_ver = release["version"] if release else ""
                if not release or update_security.version_tuple(srv_ver) <= update_security.version_tuple(CLIENT_VERSION):
                    if not silent:
                        messagebox.showinfo(
                            "Обновление",
                            f"Установлена актуальная версия «{APP_NAME}» v{CLIENT_VERSION} ({arch}).",
                            parent=self.root,
                        )
                    return
                if silent and getattr(self, "_prompted_update_ver", "") == srv_ver:
                    return
                self._prompted_update_ver = srv_ver
                notes = release["notes"].strip()
                notes_block = f"\n\nИзменения:\n{notes}" if notes else ""
                if messagebox.askyesno(
                    "Доступно обновление",
                    f"На сервере доступна новая версия «{APP_NAME}» v{srv_ver} (текущая v{CLIENT_VERSION}, {arch})."
                    f"{notes_block}\n\nСкачать и обновить сейчас?",
                    parent=self.root,
                ):
                    self._download_and_apply_update(data)

            self._net_queue.put(("result", done))

        threading.Thread(target=work, daemon=True).start()

    def _download_and_apply_update(self, info: Dict[str, Any]):
        arch = _client_arch()
        srv_ver = str(info.get("version") or "")
        url = f"{self.cfg['server_url'].rstrip('/')}/api/client/update/download?arch={arch}"
        headers = self._headers()
        self.status_lbl.configure(text=f"Загрузка обновления v{srv_ver}…")

        def work():
            try:
                release = update_security.verify_info(info, os.path.join(BASE_DIR, update_security.PUBLIC_KEY_FILENAME), arch)
                if update_security.version_tuple(release["version"]) <= update_security.version_tuple(CLIENT_VERSION):
                    raise ValueError("Обновление не новее установленной версии")
                st, raw = http_download(url, headers, timeout=120)
                if st != 200 or not raw:
                    raise RuntimeError(f"Сервер вернул код {st}")
                update_security.verify_payload(raw, release)
                err_msg = ""
            except Exception as exc:
                raw = b""
                err_msg = str(exc)

            def finish():
                if err_msg:
                    self.status_lbl.configure(text="Ошибка обновления")
                    messagebox.showerror("Обновление", f"Не удалось загрузить обновление:\n{err_msg}", parent=self.root)
                    return

                if getattr(sys, "frozen", False) and sys.platform == "win32":
                    exe_path = sys.executable
                    def launch(path):
                        # Release single-instance event before launching the verified EXE.
                        ev_handle = getattr(self.root, "_activate_event", None)
                        if ev_handle:
                            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(ev_handle))
                            self.root._activate_event = None
                        os.startfile(path)

                    try:
                        update_security.replace_executable(exe_path, raw, launch)
                        self._quit_app()
                        return
                    except PermissionError:
                        messagebox.showinfo(
                            "Обновление",
                            "Нет прав на запись в текущую папку программы. Выберите папку для сохранения нового файла.",
                            parent=self.root,
                        )
                    except Exception as exc:
                        messagebox.showerror("Обновление", f"Ошибка установки обновления:\n{exc}", parent=self.root)
                        return

                save_path = filedialog.asksaveasfilename(
                    parent=self.root,
                    title=f"Сохранить {APP_NAME} v{srv_ver}",
                    defaultextension=".exe",
                    initialfile="PoryadokClient.exe",
                    filetypes=[("Исполняемый файл", "*.exe")],
                )
                if save_path:
                    try:
                        with open(save_path, "wb") as f:
                            f.write(raw)
                        self.status_lbl.configure(text=f"Обновление v{srv_ver} сохранено")
                        messagebox.showinfo("Обновление", f"Новая версия сохранена:\n{save_path}", parent=self.root)
                    except OSError as exc:
                        messagebox.showerror("Обновление", str(exc), parent=self.root)

            self._net_queue.put(("result", finish))

        threading.Thread(target=work, daemon=True).start()

    def _download_backup(self):
        if self.user_role not in ("admin", "unit_head"):
            messagebox.showinfo("Резервная копия", "Доступно только администратору или руководителю подразделения.", parent=self.root)
            return
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        save_path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Сохранить резервную копию БД и вложений",
            defaultextension=".zip",
            initialfile=f"poryadok_backup_{ts}.zip",
            filetypes=[("ZIP-архив", "*.zip")],
        )
        if not save_path:
            return
        url = f"{self.cfg['server_url'].rstrip('/')}/api/admin/backup"
        self._download_file_async(
            url,
            save_path,
            busy_status="Создание резервной копии…",
            ok_status="Резервная копия сохранена",
            err_status="Ошибка резервного копирования",
            ok_title="Готово",
            ok_label="Резервная копия сохранена",
            err_title="Ошибка резервного копирования",
            timeout=180,
        )

    def _request(self, key, method, route, *, path=None, dialog=None, **kwargs):
        if key in self.pending:
            return
        self.pending.add(key)
        url = self.cfg["server_url"] + route
        headers = self._headers()
        self.status_lbl.configure(text="Отправка на сервер…")
        if key == "add":
            self.fab.configure(state="disabled")
        if dialog:
            dialog.send_btn.configure(state="disabled")
            dialog.entry.configure(state="disabled")
        self._set_busy(key, "disabled")

        def finish(status, data):
            self.pending.discard(key)
            self._set_busy(key, "normal")
            if key == "add":
                self.fab.configure(state="normal")
            parent = self.root
            if dialog and dialog.winfo_exists():
                parent = dialog
                dialog.entry.configure(state="normal")
                if status == 200:
                    dialog.msg_var.set("")
                    dialog.start_cooldown()
                elif not dialog.is_in_cooldown():
                    dialog.send_btn.configure(state="normal")
                dialog.entry.focus_set()
            if status != 200:
                self.status_lbl.configure(text="Изменение не подтверждено")
                detail = data.get("detail", data) if isinstance(data, dict) else data
                messagebox.showwarning("Не удалось подтвердить действие",
                    safe_tk_text(str(detail)), parent=parent)
                return
            if method in ("PATCH", "DELETE"):
                # SSE may arrive before or after the HTTP acknowledgement.
                if method == "DELETE":
                    tasks = [t for t in self.tasks if t["id"] != key]
                else:
                    # Preserve a newer snapshot if another user already advanced this task.
                    tasks = [dict(t, **data) if t["id"] == key and t == before else t for t in self.tasks]
                self._handle_sync_payload({"tasks": tasks, "is_admin": self.is_admin})
            self.status_lbl.configure(text="Сохранено" if not self.pending else "Отправка на сервер…")
            if key == "import" and isinstance(data, dict):
                lines = [
                    f"Добавлено новых поручений: {data.get('added', 0)}",
                    f"Пропущено дубликатов: {data.get('skipped_duplicates', 0)}",
                    f"Всего рабочих поручений: {data.get('total', 0)}",
                    f"Требуют привязки исполнителя: {data.get('needs_binding', 0)}",
                ]
                confs = data.get("conflicts") or []
                warns = data.get("warnings") or []
                if confs:
                    lines.append(f"Обнаружено расхождений реквизитов: {len(confs)}")
                if warns:
                    lines.append(f"Предупреждений разбора: {len(warns)}")
                messagebox.showinfo("Импорт завершён", "\n".join(lines), parent=parent)

        def send():
            try:
                if path:
                    with open(path, "rb") as source:
                        kwargs["raw_body"] = source.read()
                    headers["Content-Type"] = "application/octet-stream"
                result = http_request(method, url, headers, **kwargs)
            except Exception as exc:
                result = (None, str(exc))
            self._net_queue.put(("result", lambda: finish(*result)))
        before=next((t for t in self.tasks if t["id"]==key),None) if method=="PATCH" else None
        threading.Thread(target=send, daemon=True).start()

    def _set_busy(self, key, state):
        if key in self.cards:
            card = self.cards[key][1]
            for button in (*card.controls, *getattr(card, "quick_controls", ())):
                button.configure(state=state)

    def _send_question(self, task_id, text):
        self._request("chat:" + task_id, "POST", f"/api/tasks/{task_id}/questions",
                      json_body={"text": text}, dialog=self.open_q_dialog)

    def _matches(self,t,key):
        if key=="all":
            return True
        if key=="overdue":
            return overdue(t)
        if key=="review":
            return not t.get("done") and bool(t.get("review"))
        return not t.get("done") and not t.get("review") and bool(t.get("in_progress"))

    def _summary(self):
        p = self.pal
        keys = ("all", "progress", "review", "overdue")
        values = [sum(self._matches(t, k) for t in self.tasks) for k in keys]
        completed = sum(bool(t.get("done")) for t in self.tasks)
        unread_msgs = sum(int(t.get("unread_count") or 0) for t in self.tasks)
        unread_tasks = sum(1 for t in self.tasks if int(t.get("unread_count") or 0) > 0)
        key = (self.theme, self.is_admin, self.review_enabled, completed, unread_msgs, unread_tasks, *values)
        if self.summary_key == key:
            return
        self.summary_key = key
        for child in self.summary.winfo_children():
            child.destroy()
        self.stats = {}
        if self.is_admin:
            outer, row = rounded_panel(self.summary, p["bg"], padding=(6, 6), radius=16,
                                       border=p["surface"], outer_edge=p["border"])
            row.configure(bg=p["surface"])
            outer.pack(fill="x")
            items_meta = list(zip(keys, ("Всего", "В работе", "На проверке", "Просрочено"), p["kpi"]))
            for i, (k, label, c) in enumerate(items_meta):
                col = i * 2
                row.columnconfigure(col, weight=1, uniform="metrics")
                if i > 0:
                    sep = tk.Frame(row, bg=p["border"], width=1)
                    sep.grid(row=0, column=col - 1, sticky="ns", pady=4)
                box = tk.Frame(row, bg=p["surface"])
                box.grid(row=0, column=col, sticky="ew", padx=2)
                missing = k == "review" and not self.review_enabled

                def select(k=k):
                    if k == "review" and not self.review_enabled:
                        messagebox.showinfo("Проверка", "Нужен сервер TaskWidget 6.4", parent=self.root)
                        return
                    self._apply_filter("status", k)

                b = tk.Button(box, text="—" if missing else str(values[i]), font=("Segoe UI", 16, "bold"),
                              fg=c, bg=p["surface"], activebackground=p["hover"], activeforeground=c, bd=0,
                              relief="flat", highlightthickness=0, pady=0, cursor="hand2", command=select)
                b.pack(fill="x")
                self.stats[k] = b
                lbl_btn = tk.Label(box, text=label, bg=p["surface"], fg=p["muted"], font=("Segoe UI", 8), cursor="hand2")
                lbl_btn.bind("<Button-1>", lambda _e, fn=select: fn())
                lbl_btn.pack(fill="x", pady=(0, 1))
        else:
            total = len(self.tasks)
            row = tk.Frame(self.summary, bg=p["bg"])
            row.pack(fill="x", padx=4)
            overdue_txt = f"{values[3]} просрочено"
            for title, side, k, c, fnt in (
                (f"Выполнено {completed} из {total}", "left", "done", p["ink"], ("Segoe UI", 9, "bold")),
                (overdue_txt, "right", "overdue", p["over_fg"] if values[3] else p["muted"], ("Segoe UI", 9, "bold")),
            ):
                tk.Button(row, text=title, font=fnt, fg=c, bg=p["bg"], activebackground=p["bg"],
                          activeforeground=c, relief="flat", bd=0, cursor="hand2",
                          command=lambda key=k: self._apply_filter("status", key)).pack(side=side)
            bar = tk.Canvas(self.summary, height=10, highlightthickness=0, bg=p["bg"])
            bar.pack(fill="x", padx=4, pady=(5, 2))

            def draw(e):
                bar.delete("all")
                w = e.width
                if w < 10:
                    return
                cy = 5
                if total and total <= 12:
                    gap = 6
                    seg_w = (w - gap * (total - 1)) / total
                    for j in range(total):
                        x0 = j * (seg_w + gap) + 2
                        x1 = max(x0 + 2, (j + 1) * seg_w + j * gap - 2)
                        fill = p["progress"] if j < completed else p["progress_bg"]
                        bar.create_line(x0, cy, x1, cy, width=6, capstyle="round", fill=fill)
                else:
                    bar.create_line(3, cy, w - 3, cy, width=6, capstyle="round", fill=p["progress_bg"])
                    if total and completed:
                        fill_x = max(5, int((w - 6) * completed / total) + 3)
                        bar.create_line(3, cy, fill_x, cy, width=6, capstyle="round", fill=p["progress"])

            bar.bind("<Configure>", draw)
        if unread_msgs > 0:
            ubg, ufg = p["unread_bg"], p["unread_fg"]
            self.unread_banner = tk.Button(
                self.summary,
                text=f"Новые сообщения: {unread_msgs}  ·  Задач: {unread_tasks}",
                font=("Segoe UI", 9, "bold"),
                bg=ubg, fg=ufg, activebackground=ubg, activeforeground=ufg,
                relief="flat", bd=0, padx=10, pady=5, cursor="hand2",
                command=lambda: self._apply_filter("status", "unread"),
            )
            self.unread_banner.pack(fill="x", padx=2, pady=(6, 0))
        else:
            self.unread_banner = None
        theme_controls(self.summary, p, self.accent)

    def _prompt_completion_ref(self, task, on_confirm):
        """Напоминание исполнителю о реквизите выполненной задачи перед сдачей на проверку (с чекбоксом «Без реквизитов»)."""
        p = self.pal
        surf, alt, brd, ink, muted = p["surface"], p["surface_alt"], p["border"], p["ink"], p["muted"]
        parent_win = self.open_q_dialog if (self.open_q_dialog is not None and self.open_q_dialog.winfo_exists()) else self.root
        win = tk.Toplevel(parent_win, bg=surf)
        win.title("Реквизит выполнения")
        fixed_size(win)
        win.transient(parent_win)
        win.attributes("-topmost", True)
        apply_win11_dark_titlebar(win, self.theme == "dark")
        wrap = tk.Frame(win, bg=surf, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)

        tk.Label(
            wrap,
            text=safe_tk_text(task.get("title", "")),
            bg=surf, fg=ink, font=FONT_SMALL_BOLD, wraplength=380, justify="left",
        ).pack(anchor="w", pady=(0, 6))
        tk.Label(
            wrap,
            text="Напоминание: укажите реквизит выполненной задачи\n(например, № акта или № дела, куда подшит документ):",
            bg=surf, fg=muted, font=FONT_SMALL, justify="left",
        ).pack(anchor="w", pady=(0, 8))

        ent = tk.Entry(
            wrap, font=FONT_MAIN, width=38, relief="flat", bd=0,
            bg=alt, fg=ink, insertbackground=ink,
            highlightthickness=1, highlightbackground=brd, highlightcolor=self.accent,
        )
        ent.pack(fill="x", ipady=5, pady=(0, 8))
        ent.focus_set()

        no_ref_var = tk.BooleanVar(master=win, value=False)

        def on_toggle_no_ref():
            if no_ref_var.get():
                ent.delete(0, "end")
                ent.configure(state="disabled")
            else:
                ent.configure(state="normal")
                ent.focus_set()

        tk.Checkbutton(
            wrap, text="Без реквизитов", variable=no_ref_var, command=on_toggle_no_ref,
            bg=surf, fg=ink, selectcolor=alt, activebackground=surf, activeforeground=ink,
            font=FONT_SMALL, cursor="hand2",
        ).pack(anchor="w", pady=(0, 12))

        def do_submit():
            if no_ref_var.get():
                val = ""
            else:
                val = ent.get().strip()
                if not val:
                    messagebox.showwarning(
                        "Реквизит выполнения",
                        "Введите номер акта/дела или отметьте «Без реквизитов».",
                        parent=win,
                    )
                    ent.focus_set()
                    return
            win.destroy()
            on_confirm(val)

        ent.bind("<Return>", lambda _e: do_submit())
        win.protocol("WM_DELETE_WINDOW", win.destroy)

        btns = tk.Frame(wrap, bg=surf)
        btns.pack(fill="x")
        tk.Button(
            btns, text="Отправить", bg=self.accent, fg=self.ink,
            relief="flat", font=FONT_SMALL_BOLD, padx=14, pady=6, cursor="hand2", command=do_submit,
        ).pack(side="right", padx=(6, 0))
        tk.Button(
            btns, text="Отмена", bg=p["hover"], fg=ink,
            relief="flat", font=FONT_SMALL, padx=10, pady=6, cursor="hand2", command=win.destroy,
        ).pack(side="left")

        self._finish_dialog_theme(win)
        win.lift()
        win.focus_force()

    def _action(self,task,action):
        if self.awaiting_sync:
            self.status_lbl.configure(text="Дождитесь подключения к серверу")
            return
        tid=task["id"]
        if tid in self.pending:
            return
        if self.review_enabled:
            data={"action":action}
            if action=="return":
                from tkinter.simpledialog import askstring
                reason=askstring("На доработку","Что нужно исправить?",parent=self.root)
                if not reason or not reason.strip():
                    return
                data["reason"]=reason.strip()
            elif action=="submit" and not task.get("is_personal"):
                cur_ref = (task.get("completion_ref") or "").strip()
                if self.open_q_dialog is not None and self.open_q_dialog.winfo_exists() and self.open_q_dialog.task_id == tid:
                    typed_ref = self.open_q_dialog.ref_entry.get().strip()
                    if typed_ref:
                        cur_ref = typed_ref
                if not cur_ref:
                    def send_with_ref(ref_val: str):
                        payload = {"action": "submit"}
                        if ref_val:
                            payload["completion_ref"] = ref_val
                        self._request(tid, "PATCH", f"/api/tasks/{tid}", json_body=payload)
                    self._prompt_completion_ref(task, send_with_ref)
                    return
                data["completion_ref"] = cur_ref
        else:
            data={"in_progress":True} if action=="start" else {"done":not task.get("done"),"in_progress":False}
        self._request(tid,"PATCH",f"/api/tasks/{tid}",json_body=data)

    def _primary(self, task):
        if not self.review_enabled:
            self._action(task, "toggle")
        elif task.get("is_personal") and not task.get("done"):
            self._action(task, "submit")
        elif task.get("done") or task.get("review") or self.is_admin:
            self._task_menu(task, self.root)
        else:
            self._action(task, "submit")

    def _can_review_task(self, task) -> bool:
        if not self.is_admin:
            return False
        stage = task.get("review_stage") or "dept_head"
        if task.get("direct_from_unit_head") or stage == "unit_head":
            return self.user_role in ("unit_head", "admin")
        return True

    def _can_reassign_task(self, task) -> bool:
        if not self.is_admin or task.get("is_personal") or task.get("done"):
            return False
        if self.user_role == "dept_head" and task.get("direct_from_unit_head"):
            return False
        return True

    def _bind_assignee(self, task):
        active_users = [u for u in self.users if u.get("is_active", True)]
        if self.user_role == "dept_head" and self.user_department_id is not None:
            active_users = [u for u in active_users if u.get("department_id") == self.user_department_id]
        shared_choices: Dict[str, Dict[str, Any]] = {}
        if self.user_role in ("unit_head", "admin"):
            shared_choices["Всем (всё подразделение)"] = {"shared_scope": "unit"}
            for d in self.departments:
                if d.get("name") and d.get("id") is not None:
                    shared_choices[f"Отдел: {d['name']}"] = {"shared_scope": "department", "department_id": int(d["id"])}
        elif self.user_role == "dept_head" and self.user_department_id is not None:
            my_dept = next((d for d in self.departments if d.get("id") == self.user_department_id), None)
            dlabel = f"Отдел: {my_dept['name']}" if my_dept else "Весь мой отдел"
            shared_choices[dlabel] = {"shared_scope": "department", "department_id": int(self.user_department_id)}
        labels: Dict[str, Any] = {f"{u['full_name']} ({u['login']})": {"assignee_id": u["id"]} for u in active_users}
        all_choices: Dict[str, Any] = {}
        all_choices.update(shared_choices)
        all_choices.update(labels)
        if not all_choices:
            messagebox.showinfo("Переназначение", "Список пользователей ещё не загружен.", parent=self.root)
            return
        parent_win = self.open_q_dialog if (self.open_q_dialog and self.open_q_dialog.winfo_exists()) else self.root
        p = self.pal
        win = tk.Toplevel(parent_win, bg=p["surface"])
        win.title("Назначить / переназначить исполнителя")
        fixed_size(win)
        win.transient(parent_win)
        win.attributes("-topmost", True)
        win.grab_set()
        wrap = tk.Frame(win, bg=p["surface"], padx=16, pady=14)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text=safe_tk_text(f"Задача: {task.get('title', '')}"), bg=p["surface"], fg=p["ink"], font=FONT_SMALL_BOLD, wraplength=320, justify="left").pack(anchor="w")
        tk.Label(wrap, text=safe_tk_text(f"Текущий исполнитель: {task.get('assignee') or 'не указано'}"), bg=p["surface"], fg=p["muted"], font=FONT_SMALL).pack(anchor="w", pady=(2, 8))
        var = tk.StringVar(value=next(iter(all_choices)))
        ttk.Combobox(wrap, textvariable=var, values=list(all_choices.keys()), state="readonly", font=FONT_MAIN, width=32).pack(fill="x", pady=(0, 12))

        def apply():
            payload = all_choices.get(var.get())
            win.destroy()
            if payload is not None:
                self._request(task["id"], "PATCH", f"/api/tasks/{task['id']}",
                              json_body=dict(payload, expected={"assignee_id": task.get("assignee_id")}))

        tk.Button(wrap, text="Сохранить", bg=self.accent, fg=self.ink, relief="flat",
                  font=FONT_SMALL_BOLD, padx=12, pady=6, command=apply, cursor="hand2").pack(side="right")
        self._finish_dialog_theme(win)

    def _request_reschedule(self, task):
        p = self.pal
        win = tk.Toplevel(self.root, bg=p["surface"])
        win.title("Запрос переноса срока")
        fixed_size(win)
        win.transient(self.root)
        win.grab_set()
        wrap = tk.Frame(win, bg=p["surface"], padx=16, pady=14)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text=safe_tk_text(task.get("title", "")), bg=p["surface"], fg=p["ink"],
                 font=FONT_SMALL_BOLD, wraplength=320, justify="left").pack(anchor="w", pady=(0, 8))
        tk.Label(wrap, text="Новая дата (ДД.ММ.ГГГГ):", bg=p["surface"], fg=p["muted"], font=FONT_SMALL).pack(anchor="w")
        cur_d = task.get("date", "")
        try:
            init_d = (datetime.date.fromisoformat(cur_d) + datetime.timedelta(days=3)).strftime("%d.%m.%Y")
        except ValueError:
            init_d = datetime.date.today().strftime("%d.%m.%Y")
        d_var = tk.StringVar(value=init_d)
        tk.Entry(wrap, textvariable=d_var, font=FONT_MAIN, relief="flat", bd=0, bg=p["surface_alt"], fg=p["ink"], insertbackground=p["ink"]).pack(fill="x", pady=(2, 8))
        tk.Label(wrap, text="Причина переноса:", bg=p["surface"], fg=p["muted"], font=FONT_SMALL).pack(anchor="w")
        r_var = tk.StringVar()
        tk.Entry(wrap, textvariable=r_var, font=FONT_MAIN, relief="flat", bd=0, bg=p["surface_alt"], fg=p["ink"], insertbackground=p["ink"]).pack(fill="x", pady=(2, 12))

        def submit():
            raw = d_var.get().strip()
            try:
                dt = datetime.datetime.strptime(raw, "%d.%m.%Y").date()
            except ValueError:
                try:
                    dt = datetime.date.fromisoformat(raw)
                except ValueError:
                    messagebox.showwarning("Дата", "Введите дату в формате ДД.ММ.ГГГГ.", parent=win)
                    return
            reason = r_var.get().strip()
            if not reason:
                messagebox.showwarning("Причина", "Укажите причину переноса срока.", parent=win)
                return
            win.destroy()
            self._request(
                task["id"],
                "PATCH",
                f"/api/tasks/{task['id']}",
                json_body={"action": "request_reschedule", "new_date": dt.isoformat(), "reason": reason},
            )

        tk.Button(wrap, text="Отправить запрос", bg=self.accent, fg=self.ink, relief="flat",
                  font=FONT_SMALL_BOLD, padx=12, pady=6, command=submit, cursor="hand2").pack(side="right")
        self._finish_dialog_theme(win)

    def _reject_reschedule(self, task):
        from tkinter.simpledialog import askstring
        reason = askstring("Отклонить перенос", "Комментарий (необязательно):", parent=self.root)
        if reason is None:
            return
        self._request(
            task["id"],
            "PATCH",
            f"/api/tasks/{task['id']}",
            json_body={"action": "reject_reschedule", "reason": reason.strip()},
        )

    def _task_menu(self, task, anchor):
        menu = tk.Menu(anchor, tearoff=False)
        if not self.review_enabled:
            choices = [("Вернуть в работу" if task.get("done") else "Выполнить", "toggle")]
        elif task.get("done"):
            choices = [("Открыть заново", "reopen")] if (self.is_admin or task.get("is_personal")) else []
        elif task.get("review"):
            choices = [("Принять", "accept"), ("Вернуть на доработку", "return")] if self._can_review_task(task) else []
        else:
            submit_lbl = "Завершить" if task.get("is_personal") else "Сдать на проверку"
            choices = [(submit_lbl, "submit")]
            if not task.get("in_progress"):
                choices.insert(0, ("Взять в работу", "start"))
        for label, action in choices:
            menu.add_command(label=label, command=lambda a=action: self._action(task, a))
        if self.review_enabled and not task.get("done"):
            req_d = task.get("requested_date") or ""
            if req_d and self.is_admin:
                menu.add_command(
                    label=f"Согласовать перенос ({format_card_date(req_d)})",
                    command=lambda: self._action(task, "approve_reschedule"),
                )
                menu.add_command(
                    label="Отклонить перенос…",
                    command=lambda: self._reject_reschedule(task),
                )
            elif not req_d:
                menu.add_command(
                    label="Запросить перенос срока…",
                    command=lambda: self._request_reschedule(task),
                )
        if self._can_reassign_task(task):
            lbl = "Назначить исполнителя…" if task.get("needs_binding") else "Переназначить исполнителя…"
            menu.add_command(label=lbl, command=lambda: self._bind_assignee(task))
        menu.add_command(label="Обсуждение", command=lambda: self._open_questions(task["id"]))
        menu.add_separator()
        del_label = "Удалить…" if task.get("is_personal") else "В архив…"
        menu.add_command(label=del_label, command=lambda: self._delete_task(task["id"]))
        theme_controls(menu, self.pal, self.accent)
        menu.bind("<Unmap>", lambda e: self._after(250, menu.destroy))
        menu.tk_popup(*self.root.winfo_pointerxy())

    def _delete_task(self, task_id):
        task = next((t for t in self.tasks if t["id"] == task_id), None)
        is_pers = bool(task and task.get("is_personal"))
        title = "Удаление" if is_pers else "В архив"
        prompt = "Удалить личную задачу и её файлы?" if is_pers else "Переместить задачу в архив? Файлы и история сохранятся."
        if task_id not in self.pending and messagebox.askyesno(title, prompt, parent=self.root):
            self._request(task_id, "DELETE", f"/api/tasks/{task_id}")

    def _update_nav_style(self):
        p = self.pal
        active = 1 if self.current_tab else (2 if self.wide else 0)
        for i, b in enumerate(self.nav):
            key = self.nav_keys[i]
            is_act = active == i
            b.configure(
                fg=readable_accent(self.accent, p["surface"]) if is_act else p["muted"],
                bg=p["surface"],
                activebackground=p["hover"],
                activeforeground=readable_accent(self.accent, p["hover"]) if is_act else p["ink"],
                image=self.icons_active[key] if is_act else self.icons[key],
            )

    def _switch_tab(self, idx: int):
        self.current_tab = idx
        for i, page in enumerate(self.pages):
            if i == idx:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        self._update_nav_style()
        self._refresh_all()

    def _update_header(self):
        today = datetime.date.today()
        months = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
        self.header_title.configure(text=f"{DAYS_SHORT_RU[today.weekday()]}, {today.day} {months[today.month-1]}")
        self.section.configure(text="Календарь" if self.current_tab else (
            "Задачи отдела" if self.is_admin else ("Мои задачи" if self.cfg["only_mine"] else "Все задачи")))
        self.nav[0].configure(text="Поручения" if self.is_admin else "Задачи")
        self._summary()

    def _refresh_all(self):
        self._update_header()
        (self._render_tasks, self._render_calendar)[self.current_tab]()

    def _render_tasks(self):
        panel = self.tasks_scroll
        previous = self.cards
        self.cards = {}
        for child in panel.inner.winfo_children():
            if not hasattr(child, "controls"):
                child.destroy()
        today_iso = datetime.date.today().isoformat()
        sel_iso = self.selected_date.isoformat()

        if self.active_filter:
            kind, value = self.active_filter
            if kind == "project":
                self.filter_lbl.configure(text=f"Группа: {value}")
                items = [t for t in self.tasks if t.get("project") == value]
            elif value in ("progress","review"):
                self.filter_lbl.configure(text="В работе" if value=="progress" else "На проверке")
                items = [t for t in self.tasks if self._matches(t,value)]
            elif value == "active":
                self.filter_lbl.configure(text="Активные")
                items = [t for t in self.tasks if not t.get("done")]
            elif value == "done":
                self.filter_lbl.configure(text="Выполнены")
                items = [t for t in self.tasks if t.get("done")]
            elif value == "overdue":
                self.filter_lbl.configure(text="Просроченные")
                items = [t for t in self.tasks if overdue(t)]
            elif value == "unread":
                self.filter_lbl.configure(text="Непрочитанные сообщения")
                items = [t for t in self.tasks if int(t.get("unread_count") or 0) > 0]
            elif value == "with_questions":
                self.filter_lbl.configure(text="Задачи с вопросами")
                items = [t for t in self.tasks if len(t.get("questions") or []) > 0]
            else:
                scope = "Мои задачи" if self.cfg.get("only_mine", True) and not self.is_admin else "Все задачи"
                self.filter_lbl.configure(text=f"{scope} ({len(self.tasks)})")
                items = list(self.tasks)
        else:
            self.filter_lbl.configure(text=f"На {self.selected_date.strftime('%d.%m.%Y')}")
            items = [t for t in self.tasks if t.get("date") == sel_iso]

        query = self.query.get().strip().casefold()
        if query:
            items = [t for t in items if query in " ".join(str(t.get(k, "")) for k in
                     ("title", "assignee", "project", "tag", "date")).casefold()]
        self.tools.pack_forget()
        if self.active_filter != ("status","all") or query:
            self.filter_lbl.configure(text=self.filter_lbl.cget("text").split(" (")[0] + f" ({len(items)})   ×")
            self.tools.pack(before=self.table_box if self.wide else panel,fill="x")
        items.sort(key=lambda t: (bool(t.get("done")), t.get("date", "")))
        if self.wide:
            for _, card in previous.values():
                card.destroy()
            self._fill_table(items)
            return
        context = (self.active_filter, query, sel_iso if self.active_filter is None else None,
                   self.is_admin, bool(self.cfg.get("only_mine", True)))
        if context != self._card_page_context:
            self._card_page_context = context
            self._card_page = 0
        total = len(items)
        self._card_page_count = max(1, (total + self.CARD_PAGE_SIZE - 1) // self.CARD_PAGE_SIZE)
        self._card_page = min(self._card_page, self._card_page_count - 1)
        first = self._card_page * self.CARD_PAGE_SIZE
        items = items[first:first + self.CARD_PAGE_SIZE]
        if self._card_page_count > 1:
            self._card_pager(panel.inner, first, len(items), total)
        visible = {task["id"] for task in items}
        for tid, (_, card) in previous.items():
            if tid not in visible:
                card.destroy()

        if not items:
            tk.Label(
                self.tasks_scroll.inner,
                text="Нет задач для этого фильтра" if query or self.active_filter!=("status","all") else "Пока нет задач",
                bg=self.pal["bg"], fg=self.pal["muted"], font=FONT_MAIN, justify="center", pady=36,
            ).pack(fill="x")
            return

        card_pady = DENSITIES[self.density]["card_pady"]
        for task in items:
            tid = task["id"]
            old, card = previous.get(tid, (None, None))
            if old != task:
                if card:
                    card.destroy()
                card = self._add_task_card(panel.inner, task)
            else:
                card.pack_forget()
            card.pack(fill="x", pady=card_pady, padx=2)
            self.cards[tid] = (task, card)
            if tid in self.pending:
                self._set_busy(tid, "disabled")

        if self._card_page_count > 1:
            self._card_pager(panel.inner, first, len(items), total)

    def _card_pager(self, parent, first, count, total):
        frame = tk.Frame(parent, bg=self.pal["bg"])
        frame.pack(fill="x", pady=6)
        for delta, label, side, enabled in (
            (-1, "‹ Назад", "left", self._card_page > 0),
            (1, "Далее ›", "right", self._card_page + 1 < self._card_page_count),
        ):
            tk.Button(frame, text=label, command=lambda d=delta: self._change_card_page(d),
                      state="normal" if enabled else "disabled", font=FONT_SMALL_BOLD,
                      cursor="hand2", relief="flat", bg=self.pal["surface"],
                      fg=self.pal["ink"], padx=8).pack(side=side)
        tk.Label(frame, text=f"{first + 1}–{first + count} из {total}",
                 font=FONT_SMALL, bg=self.pal["bg"], fg=self.pal["muted"]).pack(expand=True)
        theme_controls(frame, self.pal, self.accent)

    def _change_card_page(self, delta):
        page = max(0, min(self._card_page_count - 1, self._card_page + delta))
        if page != self._card_page:
            self._card_page = page
            self._render_tasks()
            self.tasks_scroll.canvas.yview_moveto(0)

    def _add_task_card(self, parent, task: Dict[str, Any]):
        p = self.pal
        dens = DENSITIES[self.density]
        done = bool(task.get("done"))
        state, color = task_state(task, self.theme)
        bg = p["tint"][state]
        card, body = rounded_panel(parent, p["bg"], padding=dens["card_pad"], radius=14,
                                   border=bg, outer_edge=p["edge"][state])
        body.configure(bg=bg)
        tid = task["id"]
        if self.is_admin:
            bar_cv = tk.Canvas(body, width=6, height=28, bg=bg, bd=0, highlightthickness=0)
            bar_cv.pack(side="left", fill="y", padx=(2, 10), pady=1)

            def _draw_bar(e, cv=bar_cv, col=color):
                cv.delete("all")
                h = max(12, e.height)
                cv.create_line(3, 3, 3, h - 3, width=4, capstyle="round", fill=col)

            bar_cv.bind("<Configure>", _draw_bar)
        else:
            ring_key = (color, bg)
            if ring_key not in self.rings:
                self.rings[ring_key] = (
                    glyph("ring", color, bg, scale=self.dpi_scale),
                    glyph("checked", color, bg, scale=self.dpi_scale),
                )
            empty, filled = self.rings[ring_key]
            var = tk.BooleanVar(value=done)

            def mark():
                var.set(done)
                self._primary(task)

            check = tk.Checkbutton(body, variable=var, image=empty, selectimage=filled, indicatoron=False,
                                   command=mark, bg=bg, selectcolor=bg, activebackground=bg, relief="flat",
                                   bd=0, highlightthickness=0, cursor="hand2")
            check.pack(side="left", anchor="n", padx=(1, 10), pady=1)
        area = tk.Frame(body, bg=bg)
        area.pack(fill="both", expand=True)
        top = tk.Frame(area, bg=bg)
        top.pack(fill="x")
        dots_key = ("dots", p["muted"], bg)
        if dots_key not in self.rings:
            self.rings[dots_key] = glyph("dots", p["muted"], bg, scale=self.dpi_scale)
        more = tk.Button(top, image=self.rings[dots_key], bg=bg, activebackground=bg, relief="flat",
                         bd=0, highlightthickness=0, cursor="hand2", command=lambda: self._task_menu(task, more))
        more.pack(side="right")

        quick_controls = []
        if not done and not task.get("review"):
            sub_fg = p["state_fg"]["Принято"]
            send_key = ("send", sub_fg, bg)
            if send_key not in self.rings:
                self.rings[send_key] = glyph("send", sub_fg, bg, scale=self.dpi_scale * 1.25)
            sub_tip = "Завершить" if task.get("is_personal") else "Сдать на проверку"
            btn_sub = tk.Button(
                top, image=self.rings[send_key], bg=bg, activebackground=p["hover"],
                relief="flat", bd=0, highlightthickness=0, cursor="hand2", padx=3, pady=1,
                command=lambda t=task: self._action(t, "submit"),
            )
            btn_sub.pack(side="right", padx=(2, 4))
            _attach_tooltip(btn_sub, sub_tip, p)
            quick_controls.append(btn_sub)

            if not task.get("in_progress"):
                play_fg = p["state_fg"]["В работе"]
                play_key = ("play", play_fg, bg)
                if play_key not in self.rings:
                    self.rings[play_key] = glyph("play", play_fg, bg, scale=self.dpi_scale * 1.25)
                btn_play = tk.Button(
                    top, image=self.rings[play_key], bg=bg, activebackground=p["hover"],
                    relief="flat", bd=0, highlightthickness=0, cursor="hand2", padx=3, pady=1,
                    command=lambda t=task: self._action(t, "start"),
                )
                btn_play.pack(side="right", padx=(2, 2))
                _attach_tooltip(btn_play, "Взять в работу", p)
                quick_controls.append(btn_play)

        card.controls = (more,) if self.is_admin else (check, more)
        card.quick_controls = tuple(quick_controls)
        title = tk.Label(top, text=safe_tk_text(task.get("title", "")), bg=bg, fg=p["muted"] if done else p["ink"],
                         font=dens["title_font"], wraplength=310, anchor="w", justify="left", cursor="hand2")
        title.pack(side="left", fill="x", expand=True)
        # Use the width Tk actually gave the title after packing action buttons.
        title.bind("<Configure>", lambda e: title.configure(wraplength=max(1, e.width))
                   if e.width > 1 and int(title.cget("wraplength")) != e.width else None)
        title.bind("<Button-1>", lambda e: self._open_questions(tid))
        info = tk.Frame(area, bg=bg)
        info.pack(fill="x", pady=dens["info_pady"])
        date_text = format_card_date(task.get("date", ""))
        tk.Label(info, text=date_text, fg=p["over_fg"] if overdue(task) else p["muted"], bg=bg,
                 font=("Segoe UI", 9, "bold") if overdue(task) else ("Segoe UI", 9)).pack(side="right")
        state_text = state
        if task.get("is_personal"):
            state_text = f"{state} · Личная"
        elif task.get("requested_date"):
            state_text = f"{state} · Перенос"
        elif self.is_admin and task.get("needs_binding"):
            state_text = f"{state} · Привязать"
        pill_bg = p["pill_bg"].get(state, p["hover"])
        state_lbl = tk.Label(info, text=state_text, fg=color, bg=pill_bg, font=("Segoe UI", 8, "bold"),
                             padx=7, pady=1, cursor="hand2")
        state_lbl.bind("<Button-1>", lambda _e: self._task_menu(task, more))
        state_lbl.pack(side="left")
        unread = int(task.get("unread_count") or 0)
        count = len(task.get("questions") or [])
        att_count = len(task.get("attachments") or [])
        if count and not unread:
            chat_key = ("chat", p["muted"], bg, self.dpi_scale)
            if chat_key not in self.rings:
                self.rings[chat_key] = glyph("chat", p["muted"], bg, scale=self.dpi_scale)
        if self.is_admin or not self.only_mine_var.get():
            co_cnt = len(task.get("coassignees") or [])
            who = (task.get("assignee") or "Не назначен") + (f" +{co_cnt}" if co_cnt else "")
            tk.Label(info, text=safe_tk_text(who), fg=p["muted"], bg=bg,
                     font=("Segoe UI", 9), anchor="w", width=1).pack(side="left", fill="x", expand=True, padx=10)
            if unread > 0:
                ub = tk.Label(info, text=f"+{unread}", font=("Segoe UI", 8, "bold"),
                              bg=p["unread_bg"], fg=p["unread_fg"], padx=7, pady=2, cursor="hand2")
                ub.bind("<Button-1>", lambda _e: self._open_questions(tid))
                _attach_tooltip(ub, "Непрочитанные сообщения", p)
                ub.pack(side="right", padx=(4, 0))
            elif count:
                chat_lbl = tk.Label(info, text=" " + str(count), image=self.rings[chat_key], compound="left",
                                    font=("Segoe UI", 9), bg=bg, fg=p["muted"], cursor="hand2")
                chat_lbl.bind("<Button-1>", lambda _e: self._open_questions(tid))
                chat_lbl.pack(side="right", padx=(4, 0))
        else:
            if unread > 0:
                ub = tk.Label(info, text=f"+{unread}", font=("Segoe UI", 8, "bold"),
                              bg=p["unread_bg"], fg=p["unread_fg"], padx=7, pady=2, cursor="hand2")
                ub.bind("<Button-1>", lambda _e: self._open_questions(tid))
                _attach_tooltip(ub, "Непрочитанные сообщения", p)
                ub.pack(side="left", padx=(10, 4))
            elif count:
                chat_lbl = tk.Label(info, text=" " + str(count), image=self.rings[chat_key], compound="left",
                                    font=("Segoe UI", 9), bg=bg, fg=p["muted"], cursor="hand2")
                chat_lbl.bind("<Button-1>", lambda _e: self._open_questions(tid))
                chat_lbl.pack(side="left", padx=(12, 4))
            if att_count:
                att_lbl = tk.Label(info, text=f"· {att_count} ф.", font=("Segoe UI", 8), bg=bg, fg=p["muted"], cursor="hand2")
                att_lbl.bind("<Button-1>", lambda _e: self._open_questions(tid))
                att_lbl.pack(side="left", padx=(4, 0))
        theme_controls(card, p, self.accent)
        return card

    def _render_calendar(self):
        p = self.pal
        self.cal_scroll.clear()
        inner = self.cal_scroll.inner

        mbar = tk.Frame(inner, bg=p["surface"])
        mbar.pack(fill="x", pady=(2, 8))
        tk.Button(
            mbar, text="‹", font=("Segoe UI", 14, "bold"), bg=p["hover"], fg=p["ink"],
            activebackground=p["border"], relief="flat", width=3,
            cursor="hand2", command=lambda: self._shift_month(-1),
        ).pack(side="left")
        tk.Label(
            mbar, text=f"{MONTHS_RU[self.cal_month]} {self.cal_year}",
            bg=p["surface"], fg=p["ink"], font=FONT_HEADER,
        ).pack(side="left", expand=True)
        tk.Button(
            mbar, text="›", font=("Segoe UI", 14, "bold"), bg=p["hover"], fg=p["ink"],
            activebackground=p["border"], relief="flat", width=3,
            cursor="hand2", command=lambda: self._shift_month(1),
        ).pack(side="right")

        grid = tk.Frame(inner, bg=p["surface"])
        grid.pack(fill="x")
        for col, name in enumerate(DAYS_SHORT_RU, start=1):
            tk.Label(
                grid, text=name, bg=p["surface"], fg=p["over_fg"] if col >= 6 else p["muted"],
                font=FONT_SMALL_BOLD, width=4,
            ).grid(row=0, column=col, pady=3)

        from collections import Counter
        for col in range(1, 8):
            grid.columnconfigure(col, weight=1)
        counts = Counter(t.get("date") for t in self.tasks if not t.get("done"))
        today = datetime.date.today()
        weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(self.cal_year, self.cal_month)

        for r_idx, week in enumerate(weeks, start=1):
            tk.Label(grid, text=str(week[0].isocalendar()[1]), bg=p["surface"], fg=p["done_fg"], font=FONT_SMALL, width=3).grid(
                row=r_idx, column=0
            )
            for c_idx, day in enumerate(week, start=1):
                in_m = day.month == self.cal_month
                is_sel = day == self.selected_date
                is_tod = day == today
                count = counts[day.isoformat()]
                txt = str(day.day) + ("\n· " + str(count) if count else "\n")

                if is_sel:
                    bg, fg = self.accent, self.ink
                elif is_tod:
                    bg, fg = p["pill_bg"]["На доработке"], p["state_fg"]["На доработке"]
                else:
                    bg = p["surface"]
                    fg = p["muted"] if not in_m else (p["over_fg"] if c_idx >= 6 else p["ink"])

                tk.Button(
                    grid, text=txt, bg=bg, fg=fg, activebackground=p["hover"], activeforeground=fg,
                    font=FONT_SMALL_BOLD if (is_sel or is_tod) else FONT_SMALL,
                    relief="flat", bd=0, width=4, pady=4, cursor="hand2",
                    command=lambda d=day: self._select_date(d, switch_to_tasks=True),
                ).grid(row=r_idx, column=c_idx, padx=1, pady=2, sticky="ew")

        tk.Frame(inner, bg=p["border"], height=1).pack(fill="x", pady=10)

        today_iso = today.isoformat()
        cnt_all = sum(1 for t in self.tasks if not t.get("done"))
        cnt_today = sum(1 for t in self.tasks if not t.get("done") and t.get("date") == today_iso)
        cnt_over = sum(1 for t in self.tasks if overdue(t))
        cnt_unread = sum(1 for t in self.tasks if int(t.get("unread_count") or 0) > 0)
        cnt_q = sum(1 for t in self.tasks if len(t.get("questions") or []) > 0)

        for icon, title, cnt, cb in (
            ("☰", "Все активные", cnt_all, lambda: self._apply_filter("status", "active")),
            ("▣", f"Сегодня ({today.day} {MONTHS_RU[today.month].lower()})", cnt_today, lambda: self._select_date(today, True)),
            ("⏰", "Просрочено", cnt_over, lambda: self._apply_filter("status", "overdue")),
            ("●", "Непрочитанные сообщения", cnt_unread, lambda: self._apply_filter("status", "unread")),
            ("✉", "С вопросами", cnt_q, lambda: self._apply_filter("status", "with_questions")),
        ):
            self._add_counter_row(inner, icon, title, cnt, cb)

        tk.Label(inner, text="Группы / Проекты", bg=p["surface"], fg=p["state_fg"]["На доработке"], font=FONT_BOLD, anchor="w").pack(
            fill="x", pady=(10, 4)
        )
        proj_counts: Dict[str, int] = {}
        for t in self.tasks:
            proj = t.get("project", "План работы")
            proj_counts[proj] = proj_counts.get(proj, 0) + 1
        for pname, cnt in sorted(proj_counts.items()):
            self._add_counter_row(inner, "▸", pname, cnt, lambda pr=pname: self._apply_filter("project", pr))

        tk.Frame(inner, bg=p["surface"], height=60).pack(fill="x")
        theme_controls(inner, p, self.accent)

    def _add_counter_row(self, parent, icon: str, title: str, count: int, cmd):
        p = self.pal
        row = tk.Frame(parent, bg=p["surface"], cursor="hand2")
        row.pack(fill="x", pady=2)
        btn = tk.Button(
            row, text=safe_tk_text(title), font=FONT_SMALL_BOLD, bg=p["surface"], fg=p["ink"],
            activebackground=p["hover"], activeforeground=p["ink"], relief="flat", bd=0, anchor="w", padx=6, pady=4,
            cursor="hand2", command=cmd,
        )
        btn.pack(side="left", fill="x", expand=True)
        tk.Label(row, text=str(count), bg=p["hover"], fg=p["ink"], font=FONT_SMALL_BOLD, width=3, pady=2).pack(side="right", padx=6)

    def _select_date(self, day: datetime.date, switch_to_tasks: bool):
        self.selected_date = day
        self.cal_year, self.cal_month = day.year, day.month
        self.active_filter = None
        self.query.set("")
        if switch_to_tasks:
            self._switch_tab(0)

    def _apply_filter(self, kind: str, value: str):
        self.active_filter = (kind, value)
        self.query.set("")
        self._switch_tab(0)

    def _shift_month(self, delta: int):
        month = self.cal_month + delta
        year = self.cal_year
        if month < 1:
            month, year = 12, year - 1
        elif month > 12:
            month, year = 1, year + 1
        self.cal_year, self.cal_month = year, month
        self._render_calendar()

    def _switch_user(self):
        if self.pending:
            messagebox.showinfo("Сохранение", "Дождитесь ответа сервера перед сменой пользователя.", parent=self.root)
            return
        if not messagebox.askyesno(
            "Сменить пользователя",
            "Завершить текущий сеанс и войти под другой учётной записью?",
            parent=self.root,
        ):
            return
        self._replace_session()

    def _replace_session(self, settings=None):
        """End the old widget lifetime before opening a different account/server."""
        tok = self.cfg.get("session_token", "")
        srv_url = self.cfg.get("server_url", "").rstrip("/")
        new_token = (settings or {}).get("session_token", "")
        new_url = (settings or {}).get("server_url", "").rstrip("/")
        if tok and srv_url and (tok != new_token or srv_url != new_url):
            def logout():
                try:
                    http_request("POST", f"{srv_url}/api/logout", {"Authorization": f"Bearer {tok}"}, timeout=4)
                except Exception:
                    pass
            threading.Thread(target=logout, daemon=True).start()
        self._remember_geometry()
        self._close_session_ui()
        # A fresh widget owns independent queues, timers and a fresh account state.
        # Old async workers can only enqueue on their old, closed widget instance.
        cfg = dict(self.cfg)
        for key in ("session_token", "user_login", "user_full_name", "user_role", "user_id", "user_department_id"):
            cfg.pop(key, None)
        cfg.update(settings or {})
        cfg.setdefault("session_token", "")
        cfg.setdefault("user_login", "")
        cfg.setdefault("user_full_name", "")
        cfg.setdefault("user_role", "employee")
        bump_cache_session_generation()
        save_config(cfg)
        save_cache([])
        for child in list(self.root.winfo_children()):
            child.destroy()
        if hasattr(self.root, "app"):
            del self.root.app
        self.root.attributes("-alpha", 1.0)
        self.root.attributes("-topmost", False)
        start_client(self.root, cfg, getattr(self.root, "_activate_event", None))

    def _quit_app(self):
        if self.pending:
            messagebox.showinfo("Сохранение", "Дождитесь ответа сервера перед выходом.", parent=self.root)
            return
        self._remember_geometry()
        save_config(self.cfg)
        self._close_session_ui()
        self.root.destroy()


def main():
    _cleanup_old_exe()
    enable_windows_dpi_awareness()
    setup_windows_app_identity()
    event = None
    if sys.platform == "win32":
        # Local namespace isolates Windows sessions. A second launch signals the first.
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
        kernel.CreateEventW.restype = ctypes.c_void_p
        ctypes.set_last_error(0)
        event = kernel.CreateEventW(None, False, False, r"Local\TaskWidgetClient.Activate")
        if not event:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            if not kernel.SetEvent(ctypes.c_void_p(event)):
                raise ctypes.WinError(ctypes.get_last_error())
            return
    cfg = load_config()
    root = tk.Tk()
    root._activate_event = event
    start_client(root, cfg, event)
    root.mainloop()


def start_client(root, cfg, event=None):
    def open_widget(settings=None):
        if settings:
            bump_cache_session_generation()
            cfg.update(settings)
            save_config(cfg)
            save_cache([])
            root.unbind("<Return>")
            for child in root.winfo_children():
                child.destroy()
        free_size(root)
        root.app = DesktopTaskWidget(root, cfg, load_cached_tasks=False)
        root.after_idle(root.app.show_window)

    def activate():
        if hasattr(root, "app"):
            root.app.show_window()
        else:
            root.deiconify()
            root.lift()
            root.focus_force()

    watch_activation(root, event, activate)
    try:
        _validate_server_url(str(cfg.get("server_url", "")))
    except URLError:
        # Migration from old HTTP LAN address: keep login name, require a secure login.
        cfg["session_token"] = ""
        old_url = str(cfg.get("server_url", ""))
        if old_url.startswith("http://"):
            cfg["server_url"] = "https://" + old_url[len("http://"):]
        else:
            cfg["server_url"] = DEFAULT_CONFIG["server_url"]
        bump_cache_session_generation()
        save_config(cfg)
        save_cache([])
    if cfg.get("user_login", "").strip() and cfg.get("session_token", "").strip():
        open_widget()
    else:
        root.withdraw()  # On Windows a close request sent to a half-built form is lost; the form shows itself when ready.
        root.title(APP_NAME)
        if os.path.exists(ICON_FILE):
            try:
                root.iconbitmap(ICON_FILE)
            except Exception:
                pass
        set_font_scale(root, _dpi_scale(root))
        track_dpi(root)
        root.minsize(1, 1)
        root.geometry("")
        fixed_size(root)
        _populate_login_form(root, cfg, open_widget)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        show_fatal_error("Ошибка запуска клиента", traceback.format_exc())
        sys.exit(1)
