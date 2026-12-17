"""Mouse and keyboard injection.

`WindowsInputDriver` talks to user32!SendInput directly through ctypes:
- typing uses KEYEVENTF_UNICODE, so any script (Hebrew, Arabic, emoji) works
  regardless of the active keyboard layout;
- every event we inject carries a tag in dwExtraInfo, so the low-level hooks in
  `winhooks` can tell our input apart from the user's real mouse and keyboard.

`RecordingDriver` is a stand-in used by the tests and on non-Windows systems.
"""

from __future__ import annotations

import sys
import time
from abc import ABC, abstractmethod

from .actions import MODIFIERS, normalize_key

INJECTED_TAG = 0x46524545  # "FREE" - marks events injected by FreeFall

BUTTONS = ("left", "right", "middle", "back", "forward")


class InputDriver(ABC):
    """Physical-pixel, virtual-desktop coordinates throughout."""

    @abstractmethod
    def move(self, x: int, y: int) -> None: ...

    @abstractmethod
    def button(self, button: str, down: bool) -> None: ...

    @abstractmethod
    def wheel(self, clicks_y: int, clicks_x: int) -> None:
        """clicks_y > 0 scrolls down; clicks_x > 0 scrolls right."""

    @abstractmethod
    def key(self, name: str, down: bool) -> None:
        """A canonical key name from `actions.normalize_key`."""

    @abstractmethod
    def type_text(self, text: str, chunk_delay: float = 0.0) -> None: ...

    @abstractmethod
    def cursor_pos(self) -> tuple[int, int]: ...

    def clipboard_get(self) -> str | None:
        """Current clipboard text, or None if it holds no text."""
        return None

    def clipboard_set(self, text: str) -> None:
        raise NotImplementedError("clipboard not available")

    # -- helpers built on the primitives ------------------------------------

    def click(self, button: str = "left", count: int = 1) -> None:
        for i in range(count):
            self.button(button, True)
            self.button(button, False)
            if i + 1 < count:
                time.sleep(0.03)

    def press_combo(self, mods: list[str], key: str | None, repeat: int = 1) -> None:
        for _ in range(max(1, repeat)):
            for m in mods:
                self.key(m, True)
            if key is not None:
                self.key(key, True)
                self.key(key, False)
            for m in reversed(mods):
                self.key(m, False)

    def release_all(self) -> None:
        """Best-effort: let go of anything that might still be held."""
        for b in ("left", "right", "middle"):
            try:
                self.button(b, False)
            except Exception:
                pass
        for m in MODIFIERS:
            try:
                self.key(m, False)
            except Exception:
                pass


class RecordingDriver(InputDriver):
    """Records calls instead of injecting input."""

    def __init__(self, width: int = 1920, height: int = 1080):
        self.events: list[tuple] = []
        self.pos = (width // 2, height // 2)

    def move(self, x, y):
        self.pos = (x, y)
        self.events.append(("move", x, y))

    def button(self, button, down):
        self.events.append(("button", button, down))

    def wheel(self, clicks_y, clicks_x):
        self.events.append(("wheel", clicks_y, clicks_x))

    def key(self, name, down):
        self.events.append(("key", name, down))

    def type_text(self, text, chunk_delay=0.0):
        self.events.append(("type", text))

    def cursor_pos(self):
        return self.pos

    def clipboard_get(self):
        return getattr(self, "clipboard", None)

    def clipboard_set(self, text):
        self.clipboard = text
        self.events.append(("clipboard", text))

    def release_all(self):
        self.events.append(("release_all",))


def default_driver() -> InputDriver:
    if sys.platform == "win32":
        return WindowsInputDriver()
    if sys.platform == "darwin":
        try:
            from .mac.input import MacInputDriver

            return MacInputDriver()
        except ImportError:
            pass
    if sys.platform.startswith("linux"):
        try:
            from .linux.input import LinuxInputDriver

            return LinuxInputDriver()
        except Exception:  # no X server, python-xlib missing, or no XTEST
            pass
    return RecordingDriver()


if sys.platform == "win32":  # pragma: no cover - exercised by the Windows CI job
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)

    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
    user32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
    user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
    user32.VkKeyScanW.argtypes = (wintypes.WCHAR,)
    user32.VkKeyScanW.restype = ctypes.c_short
    user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
    user32.MapVirtualKeyW.restype = wintypes.UINT
    user32.VkKeyScanExW.argtypes = (wintypes.WCHAR, ctypes.c_void_p)
    user32.VkKeyScanExW.restype = ctypes.c_short
    user32.MapVirtualKeyExW.argtypes = (wintypes.UINT, wintypes.UINT, ctypes.c_void_p)
    user32.MapVirtualKeyExW.restype = wintypes.UINT
    user32.GetKeyboardLayout.argtypes = (wintypes.DWORD,)
    user32.GetKeyboardLayout.restype = ctypes.c_void_p
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.c_void_p)
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetKeyState.argtypes = (ctypes.c_int,)
    user32.GetKeyState.restype = ctypes.c_short

    class GUITHREADINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                    ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                    ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]

    user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(GUITHREADINFO))
    user32.SendMessageTimeoutW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                           wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t))
    user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

    def _focus_window() -> int:
        """The window that receives the keys (the focused control of the foreground app)."""
        gti = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
        if user32.GetGUIThreadInfo(0, ctypes.byref(gti)):
            return gti.hwndFocus or gti.hwndActive or 0
        return user32.GetForegroundWindow() or 0

    def _wait_until_read(hwnd: int, timeout_ms: int = 300) -> None:
        """Return once the app has taken the keys sent so far. A message sent to its window is
        answered only when its thread is back in its message loop; doing it twice means the key
        queued before it has been read (and turned into text) too."""
        if not hwnd:
            return
        res = ctypes.c_size_t()
        for _ in range(2):
            if not user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, timeout_ms, ctypes.byref(res)):  # WM_NULL
                return  # SMTO_ABORTIFHUNG: a hung app is not waited for

    INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
    MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
    MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
    MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP = 0x0080, 0x0100
    MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
    MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004
    WHEEL_DELTA = 120
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79

    VK = {
        "ctrl": 0xA2, "alt": 0xA4, "shift": 0xA0, "win": 0x5B,
        "enter": 0x0D, "escape": 0x1B, "tab": 0x09, "backspace": 0x08, "delete": 0x2E,
        "insert": 0x2D, "space": 0x20, "home": 0x24, "end": 0x23, "pageup": 0x21,
        "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
        "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91, "printscreen": 0x2C,
        "pause": 0x13, "contextmenu": 0x5D,
        "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF, "play_pause": 0xB3,
        **{f"f{i}": 0x6F + i for i in range(1, 25)},
    }
    EXTENDED = {
        "insert", "delete", "home", "end", "pageup", "pagedown", "left", "up", "right",
        "down", "numlock", "printscreen", "contextmenu", "win",
        "volume_mute", "volume_down", "volume_up", "play_pause",
    }

    def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, INJECTED_TAG)
        return inp

    def _kbd(vk: int, scan: int, flags: int) -> INPUT:
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.ki = KEYBDINPUT(vk, scan, flags, 0, INJECTED_TAG)
        return inp

    def _send(inputs: list[INPUT]) -> None:
        if not inputs:
            return
        arr = (INPUT * len(inputs))(*inputs)
        sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
        if sent != len(inputs):
            err = ctypes.get_last_error()
            raise OSError(
                f"SendInput injected {sent}/{len(inputs)} events (error {err}). "
                "Windows blocks input to apps running as administrator unless "
                "FreeFall also runs as administrator."
            )

    class WindowsInputDriver(InputDriver):
        def _virtual_screen(self) -> tuple[int, int, int, int]:
            gsm = user32.GetSystemMetrics
            return (
                gsm(SM_XVIRTUALSCREEN),
                gsm(SM_YVIRTUALSCREEN),
                gsm(SM_CXVIRTUALSCREEN),
                gsm(SM_CYVIRTUALSCREEN),
            )

        def move(self, x: int, y: int) -> None:
            vx, vy, vw, vh = self._virtual_screen()
            nx = round((x - vx) * 65535 / max(vw - 1, 1))
            ny = round((y - vy) * 65535 / max(vh - 1, 1))
            _send([_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)])
            cx, cy = self.cursor_pos()
            if abs(cx - x) > 1 or abs(cy - y) > 1:
                user32.SetCursorPos(int(x), int(y))  # exact correction

        def button(self, button: str, down: bool) -> None:
            if button == "left":
                flags, data = (MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP), 0
            elif button == "right":
                flags, data = (MOUSEEVENTF_RIGHTDOWN if down else MOUSEEVENTF_RIGHTUP), 0
            elif button == "middle":
                flags, data = (MOUSEEVENTF_MIDDLEDOWN if down else MOUSEEVENTF_MIDDLEUP), 0
            elif button in ("back", "forward"):
                flags = MOUSEEVENTF_XDOWN if down else MOUSEEVENTF_XUP
                data = 1 if button == "back" else 2
            else:
                raise ValueError(f"unknown mouse button {button!r}")
            _send([_mouse(flags, data=data)])

        def wheel(self, clicks_y: int, clicks_x: int) -> None:
            events = []
            if clicks_y:
                # Windows: positive delta scrolls up, so invert.
                events.append(_mouse(MOUSEEVENTF_WHEEL, data=-clicks_y * WHEEL_DELTA))
            if clicks_x:
                events.append(_mouse(MOUSEEVENTF_HWHEEL, data=clicks_x * WHEEL_DELTA))
            _send(events)

        def _vk_for(self, name: str) -> tuple[int, bool, bool]:
            """-> (vk, extended, needs_shift)."""
            if name in VK:
                return VK[name], name in EXTENDED, False
            if len(name) == 1:
                ch = name
                if "a" <= ch <= "z":
                    return ord(ch.upper()), False, False
                if "0" <= ch <= "9":
                    return ord(ch), False, False
                res = user32.VkKeyScanW(ch)
                if res == -1:
                    raise KeyError(ch)
                return res & 0xFF, False, bool((res >> 8) & 1)
            raise KeyError(name)

        def key(self, name: str, down: bool) -> None:
            name = normalize_key(name)
            try:
                vk, ext, _ = self._vk_for(name)
            except KeyError:
                if down and len(name) == 1:  # character not on the current layout
                    self.type_text(name)
                return
            scan = user32.MapVirtualKeyW(vk, 0)
            flags = (0 if down else KEYEVENTF_KEYUP) | (KEYEVENTF_EXTENDEDKEY if ext else 0)
            _send([_kbd(vk, scan, flags)])

        def press_combo(self, mods: list[str], key: str | None, repeat: int = 1) -> None:
            mods = list(mods)
            if key is not None and len(key) == 1 and mods:
                # e.g. ctrl++ needs shift on a US layout
                try:
                    _, _, needs_shift = self._vk_for(key)
                except KeyError:
                    needs_shift = False
                if needs_shift and "shift" not in mods:
                    mods.append("shift")
            super().press_combo(mods, key, repeat)

        def type_text(self, text: str, chunk_delay: float = 0.0, settle=None) -> None:
            """Type like a real keyboard: each character the active keyboard layout has is
            sent as its own key (with Shift when needed); only characters it lacks (emoji,
            Hebrew on an English layout, ...) go as Unicode "packets". Some apps (Windows 11
            Notepad) mishandle a run of packets: "FreeFall was here" became "FreeFall eeeeeeee"."""
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            layout = user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None))
            lang = (layout or 0) & 0x3FF
            ime = lang in (0x04, 0x11, 0x12)  # Chinese, Japanese, Korean: keys would go through the IME
            caps = bool(user32.GetKeyState(0x14) & 1)
            target = _focus_window()
            pace = chunk_delay
            for ch in text:
                down: list[INPUT] = []
                up: list[INPUT] = []
                if ch == "\n" or ch == "\t":
                    vk = 0x0D if ch == "\n" else 0x09
                    down.append(_kbd(vk, 0, 0))
                    up.append(_kbd(vk, 0, KEYEVENTF_KEYUP))
                else:
                    # When each character is checked, send it as itself (a Unicode packet): it does
                    # not depend on the keyboard layout ("." came out as "ץ" on a Hebrew layout).
                    keys = None if (settle is not None or ime or (caps and ch.isalpha())) else self._layout_key(ch, layout)
                    if keys is not None:
                        vk, scan, shift = keys
                        if shift:
                            down.append(_kbd(0xA0, 0x2A, 0))  # left shift
                        down.append(_kbd(vk, scan, 0))
                        up.append(_kbd(vk, scan, KEYEVENTF_KEYUP))
                        if shift:
                            up.append(_kbd(0xA0, 0x2A, KEYEVENTF_KEYUP))
                    else:
                        units = ch.encode("utf-16-le")
                        codes = [int.from_bytes(units[i : i + 2], "little") for i in range(0, len(units), 2)]
                        if len(codes) == 1:
                            down.append(_kbd(0, codes[0], KEYEVENTF_UNICODE))
                            up.append(_kbd(0, codes[0], KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
                        else:
                            # An emoji and other characters outside the basic plane are two UTF-16
                            # halves: each half goes down and up in order, as one unit (held apart,
                            # Notepad dropped the first half).
                            for code in codes:
                                down.append(_kbd(0, code, KEYEVENTF_UNICODE))
                                down.append(_kbd(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
                if settle is not None:
                    # Hold the keys until the character is really in the text: apps that take
                    # keys asynchronously (Windows 11 Notepad) read Shift and Unicode packets
                    # late, so "The quick brown fox" came out as "The ggggg ggggg ggg". A character
                    # that never arrives (Notepad dropped the first letter after a space while it
                    # checked spelling) is sent again, up to twice.
                    for _attempt in range(3):
                        _send(down)
                        arrived = settle()
                        _send(up)
                        if arrived is not False:
                            break
                else:
                    _send(down + up)
                    _wait_until_read(target)
                if pace:
                    time.sleep(pace)

        @staticmethod
        def _layout_key(ch: str, layout) -> tuple[int, int, bool] | None:
            """(virtual key, scan code, shift) for a character on this keyboard layout, or None
            if the layout lacks it or it needs Ctrl/Alt (AltGr), which could trigger shortcuts."""
            if len(ch.encode("utf-16-le")) != 2:
                return None
            res = user32.VkKeyScanExW(ch, layout)
            if res == -1:
                return None
            vk, mods = res & 0xFF, (res >> 8) & 0xFF
            if mods & 0b110 or vk in (0, 0xFF):
                return None
            scan = user32.MapVirtualKeyExW(vk, 0, layout)  # MAPVK_VK_TO_VSC
            return vk, scan, bool(mods & 1)

        def cursor_pos(self) -> tuple[int, int]:
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            return pt.x, pt.y

        @staticmethod
        def _open_clipboard():
            import win32clipboard

            for _ in range(20):  # another app may hold it briefly
                try:
                    win32clipboard.OpenClipboard()
                    return win32clipboard
                except Exception:
                    time.sleep(0.025)
            raise OSError("the clipboard is busy")

        def clipboard_get(self) -> str | None:
            cb = self._open_clipboard()
            try:
                if cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT):
                    return cb.GetClipboardData(cb.CF_UNICODETEXT)
                return None
            finally:
                cb.CloseClipboard()

        def clipboard_set(self, text: str) -> None:
            cb = self._open_clipboard()
            try:
                cb.EmptyClipboard()
                cb.SetClipboardData(cb.CF_UNICODETEXT, text)
                try:  # keep agent pastes out of clipboard history and cloud sync
                    fmt = cb.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing")
                    cb.SetClipboardData(fmt, b"\0")
                except Exception:
                    pass
            finally:
                cb.CloseClipboard()
