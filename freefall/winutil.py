"""Small Win32 helpers. Every function is a safe no-op off Windows."""

from __future__ import annotations

import os
import time
import sys
from contextlib import contextmanager
from dataclasses import dataclass

IS_WINDOWS = sys.platform == "win32"


@dataclass
class ForegroundInfo:
    hwnd: int
    title: str
    process: str  # executable name, lower-case, e.g. "chrome.exe"

    def describe(self) -> str:
        if not self.hwnd:
            return "unknown"
        if self.title:
            return f"{self.title} ({self.process})" if self.process else self.title
        return self.process or "unknown"


if IS_WINDOWS:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.SetWindowDisplayAffinity.argtypes = (wintypes.HWND, wintypes.DWORD)
    user32.GetWindowDisplayAffinity.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
    user32.SetWindowLongW.restype = wintypes.LONG
    user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.IsWindow.argtypes = (wintypes.HWND,)
    user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
    user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x0, 0x11
    GWL_EXSTYLE = -20
    WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_NOACTIVATE = 0x80000, 0x20, 0x08000000

    def set_dpi_awareness() -> None:
        try:  # Per-monitor v2: coordinates are physical pixels on every monitor.
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            return
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass

    def _process_name(pid: int) -> str:
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
            return ""
        finally:
            kernel32.CloseHandle(h)

    def foreground() -> ForegroundInfo:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ForegroundInfo(0, "", "")
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return ForegroundInfo(int(hwnd), buf.value, _process_name(pid.value))

    def exclude_from_capture(hwnd: int, on: bool = True) -> bool:
        """Hide one of our windows from every screen capture (Windows 10 2004+)."""
        return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if on else WDA_NONE))

    def display_affinity(hwnd: int) -> int:
        v = wintypes.DWORD()
        user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(v))
        return int(v.value)

    def is_visible(hwnd: int) -> bool:
        return bool(user32.IsWindowVisible(hwnd))

    _dwmapi = None

    def _dwm():
        global _dwmapi
        if _dwmapi is None:
            _dwmapi = ctypes.WinDLL("dwmapi")
            _dwmapi.DwmSetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
        return _dwmapi

    def dwm_flush() -> None:
        """Wait for the compositor's next frame, so a change is on screen."""
        try:
            _dwm().DwmFlush()
        except Exception:
            time.sleep(0.02)

    def cloak(hwnd: int, on: bool) -> bool:
        """Make a window invisible (still composed) without hiding it."""
        val = wintypes.BOOL(1 if on else 0)
        try:
            return _dwm().DwmSetWindowAttribute(hwnd, 13, ctypes.byref(val), ctypes.sizeof(val)) == 0  # DWMWA_CLOAK
        except Exception:
            return False

    def set_click_through(hwnd: int, enabled: bool) -> None:
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enabled:
            ex |= WS_EX_LAYERED | WS_EX_TRANSPARENT
        else:
            ex &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)

    def set_no_activate(hwnd: int, enabled: bool) -> None:
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ex = (ex | WS_EX_NOACTIVATE) if enabled else (ex & ~WS_EX_NOACTIVATE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)

    def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
        r = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return r.left, r.top, r.right, r.bottom

    def activate(hwnd: int) -> bool:
        """Bring a window to the foreground, working around focus-stealing rules."""
        if not hwnd or not user32.IsWindow(hwnd):
            return False
        fg = user32.GetForegroundWindow()
        cur = kernel32.GetCurrentThreadId()
        fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        if fg_thread and fg_thread != cur:
            attached = bool(user32.AttachThreadInput(cur, fg_thread, True))
        try:
            return bool(user32.SetForegroundWindow(hwnd))
        finally:
            if attached:
                user32.AttachThreadInput(cur, fg_thread, False)

else:

    def set_dpi_awareness() -> None:
        pass

    def foreground() -> ForegroundInfo:
        return ForegroundInfo(0, "", "")

    def exclude_from_capture(hwnd: int, on: bool = True) -> bool:
        return False

    def display_affinity(hwnd: int) -> int:
        return 0

    def is_visible(hwnd: int) -> bool:
        return False

    def dwm_flush() -> None:
        pass

    def cloak(hwnd: int, on: bool) -> bool:
        return False

    def set_click_through(hwnd: int, enabled: bool) -> None:
        pass

    def set_no_activate(hwnd: int, enabled: bool) -> None:
        pass

    def window_rect(hwnd: int):
        return None

    def activate(hwnd: int) -> bool:
        return False


@contextmanager
def pass_clicks_through(hwnds: list[int], x: int, y: int):
    """If (x, y) lands on one of our own windows, let the click fall through
    to the app underneath for the duration of the action."""
    touched = []
    for h in hwnds:
        r = window_rect(h) if h else None
        if r and r[0] <= x < r[2] and r[1] <= y < r[3]:
            set_click_through(h, True)
            touched.append(h)
    try:
        yield
    finally:
        for h in touched:
            set_click_through(h, False)


@contextmanager
def hidden_from_capture(hwnds: list[int]):
    """Keep our own windows out of one screenshot without hiding them.

    They are excluded from capture only for the moment of the grab, so they
    never cover what the agent needs to see, yet still show up in the user's
    own screenshots and screen recordings. Windows that refuse the display
    affinity are cloaked for that moment instead.
    """
    excluded: list[int] = []
    cloaked: list[int] = []
    for h in hwnds:
        if not h or not is_visible(h):
            continue
        if exclude_from_capture(h, True):
            excluded.append(h)
        elif cloak(h, True):
            cloaked.append(h)
    if excluded or cloaked:
        dwm_flush()
        dwm_flush()  # the change is applied on one frame and presented on the next
    try:
        yield
    finally:
        for h in excluded:
            exclude_from_capture(h, False)
        for h in cloaked:
            cloak(h, False)
