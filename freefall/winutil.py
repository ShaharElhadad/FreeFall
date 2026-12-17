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
    user32.IsIconic.argtypes = (wintypes.HWND,)
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.BringWindowToTop.argtypes = (wintypes.HWND,)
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

    user32.SetLayeredWindowAttributes.argtypes = (wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD)
    user32.WindowFromPoint.argtypes = (wintypes.POINT,)
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetAncestor.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, wintypes.UINT)
    LWA_ALPHA = 0x2
    SWP_FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0020  # NOSIZE | NOMOVE | NOACTIVATE | FRAMECHANGED
    HWND_TOPMOST, HWND_NOTOPMOST, HWND_BOTTOM = -1, -2, 1

    def make_input_transparent(hwnds: list[int]) -> list[tuple[int, int]]:
        """Let mouse input fall through these windows. Returns what to restore."""
        changed = []
        for h in hwnds:
            ex = user32.GetWindowLongW(h, GWL_EXSTYLE)
            # Only layered (translucent) windows, like the bar and the glow, become
            # click-through by style; an opaque window that is in the way is sent
            # behind for the moment instead (see pass_clicks_through).
            if not ex & WS_EX_LAYERED or ex & WS_EX_TRANSPARENT:
                continue
            user32.SetWindowLongW(h, GWL_EXSTYLE, ex | WS_EX_TRANSPARENT)
            user32.SetWindowPos(h, None, 0, 0, 0, 0, SWP_FLAGS | 0x0004)  # + NOZORDER: apply the style now
            changed.append((h, ex))
        return changed

    def restore_input(changed: list[tuple[int, int]]) -> None:
        for h, ex in changed:
            user32.SetWindowLongW(h, GWL_EXSTYLE, ex)
            user32.SetWindowPos(h, None, 0, 0, 0, 0, SWP_FLAGS | 0x0004)

    def own_window_at(x: int, y: int, hwnds: list[int]) -> int:
        """Which of our windows would receive a click at (x, y), if any."""
        h = user32.WindowFromPoint(wintypes.POINT(x, y))
        if not h:
            return 0
        root = user32.GetAncestor(h, 2) or h  # GA_ROOT
        for own in hwnds:
            if own and int(root) == int(own):
                return own
        return 0

    def send_to_back(hwnd: int) -> bool:
        user32.SetWindowPos(hwnd, wintypes.HWND(HWND_NOTOPMOST), 0, 0, 0, 0, SWP_FLAGS)
        return bool(user32.SetWindowPos(hwnd, wintypes.HWND(HWND_BOTTOM), 0, 0, 0, 0, SWP_FLAGS))

    def bring_to_top(hwnd: int) -> None:
        user32.SetWindowPos(hwnd, wintypes.HWND(HWND_TOPMOST), 0, 0, 0, 0, SWP_FLAGS)

    def set_no_activate(hwnd: int, enabled: bool) -> None:
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ex = (ex | WS_EX_NOACTIVATE) if enabled else (ex & ~WS_EX_NOACTIVATE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)

    user32.ScreenToClient.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)

    def window_at(x: int, y: int) -> tuple[int, int]:
        """(deepest window, its top-level window) at a screen point."""
        h = user32.WindowFromPoint(wintypes.POINT(x, y))
        if not h:
            return 0, 0
        return int(h), int(user32.GetAncestor(h, 2) or h)

    def class_name(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def post_mouse(hwnd: int, msg: int, x: int, y: int, wparam: int = 0) -> bool:
        """Post a mouse message to a window at screen point (x, y), without moving the cursor."""
        pt = wintypes.POINT(x, y)
        user32.ScreenToClient(hwnd, ctypes.byref(pt))
        lparam = ((pt.y & 0xFFFF) << 16) | (pt.x & 0xFFFF)
        return bool(user32.PostMessageW(hwnd, msg, wparam, lparam))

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
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE: a minimised window comes back first
            user32.BringWindowToTop(hwnd)
            if user32.SetForegroundWindow(hwnd) and user32.GetForegroundWindow() == hwnd:
                return True
            # Windows lets a process take the foreground only if it sent the last input. A
            # background process (an MCP server started by an agent) sends a mouse move of
            # zero pixels, tagged as FreeFall's own, and asks again.
            _nudge_input()
            user32.SetForegroundWindow(hwnd)
            for _ in range(10):
                if user32.GetForegroundWindow() == hwnd:
                    return True
                time.sleep(0.02)
            return False
        finally:
            if attached:
                user32.AttachThreadInput(cur, fg_thread, False)

    def _nudge_input() -> None:
        from .winput import INJECTED_TAG

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class _U(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("pad", ctypes.c_byte * 32)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        inp = INPUT(type=0)
        inp.mi = MOUSEINPUT(0, 0, 0, 0x0001, 0, INJECTED_TAG)  # MOUSEEVENTF_MOVE, no movement
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

else:
    IS_MAC = sys.platform == "darwin"
    IS_LINUX = sys.platform.startswith("linux")

    def set_dpi_awareness() -> None:
        pass

    def foreground() -> ForegroundInfo:
        if IS_MAC:
            try:
                from .mac.system import foreground as mac_foreground

                return mac_foreground()
            except Exception:
                pass
        if IS_LINUX:
            try:
                from .linux.system import foreground as linux_foreground

                return linux_foreground()
            except Exception:
                pass
        return ForegroundInfo(0, "", "")

    def exclude_from_capture(hwnd: int, on: bool = True) -> bool:
        if IS_MAC:
            from .mac.system import exclude_from_capture as mac_exclude

            return mac_exclude(hwnd, on)
        return False

    def display_affinity(hwnd: int) -> int:
        return 0

    def is_visible(hwnd: int) -> bool:
        if not hwnd:
            return False
        if IS_LINUX:
            from .linux.system import is_registered

            return is_registered(hwnd)
        if not IS_MAC:
            return False
        from .mac.system import _REGISTERED

        return int(hwnd) in _REGISTERED

    def dwm_flush() -> None:
        if IS_MAC or IS_LINUX:
            time.sleep(0.02)  # let the window server (or compositor) apply the change

    def cloak(hwnd: int, on: bool) -> bool:
        if IS_LINUX:
            from .linux.system import cloak as linux_cloak

            return linux_cloak(hwnd, on)
        return False

    def set_click_through(hwnd: int, enabled: bool) -> None:
        pass

    def set_no_activate(hwnd: int, enabled: bool) -> None:
        pass

    def make_input_transparent(hwnds: list[int]) -> list[tuple[int, int]]:
        return []

    def restore_input(changed: list[tuple[int, int]]) -> None:
        pass

    def own_window_at(x: int, y: int, hwnds: list[int]) -> int:
        return 0

    def send_to_back(hwnd: int) -> bool:
        return False

    def bring_to_top(hwnd: int) -> None:
        pass

    def window_rect(hwnd: int):
        return None

    def window_at(x: int, y: int) -> tuple[int, int]:
        return 0, 0

    def class_name(hwnd: int) -> str:
        return ""

    def post_mouse(hwnd: int, msg: int, x: int, y: int, wparam: int = 0) -> bool:
        return False

    def activate(hwnd: int) -> bool:
        if IS_MAC and hwnd:
            try:
                from .mac.system import activate as mac_activate

                return mac_activate(hwnd)
            except Exception:
                return False
        if IS_LINUX and hwnd:
            try:
                from .linux.system import activate as linux_activate

                return linux_activate(hwnd)
            except Exception:
                return False
        return False


# Mouse messages
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0200, 0x0201, 0x0202, 0x0203
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
MK_LBUTTON, MK_RBUTTON = 0x0001, 0x0002

# Top-level window classes known to act on mouse messages posted to them, so the
# agent can click there without touching the user's cursor (checked by the
# Windows tests): Chromium browsers and Electron apps, and Qt apps.
BACKGROUND_CLASSES = ("Chrome_WidgetWin_",)
BACKGROUND_PREFIXES = ("Qt",)


def accepts_background_input(root_hwnd: int) -> bool:
    cls = class_name(root_hwnd) if root_hwnd else ""
    return cls.startswith(BACKGROUND_CLASSES) or cls.startswith(BACKGROUND_PREFIXES)


@contextmanager
def pass_clicks_through(hwnds: list[int], *points):
    """For the whole action, mouse input goes through our windows to the app
    underneath. `points` (x, y) are where the action will press; if one still
    lands on our window (some windows ignore the transparent style), that
    window is moved behind the others for the moment of the action."""
    pts = [p for p in points if p is not None]
    if len(pts) == 2 and all(isinstance(v, (int, float)) for v in pts):
        pts = [tuple(pts)]  # called as (hwnds, x, y)
    changed = make_input_transparent([h for h in hwnds if h and is_visible(h)])
    lowered: list[int] = []
    try:
        for x, y in pts:
            h = own_window_at(int(x), int(y), hwnds)
            if h and h not in lowered and send_to_back(h):
                lowered.append(h)
        yield
    finally:
        restore_input(changed)
        for h in lowered:
            bring_to_top(h)


def register_own_window(hwnd: int) -> None:
    """Tell the platform layer about one of FreeFall's own windows (needed on macOS)."""
    if sys.platform == "darwin":
        from .mac.system import register_window

        register_window(hwnd)
    elif sys.platform.startswith("linux"):
        from .linux.system import register_window as linux_register

        linux_register(hwnd)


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
