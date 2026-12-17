"""Global hotkey and low-level input hooks (Windows).

* A registered hotkey (default ctrl+alt+space) summons FreeFall from anywhere.
* While the agent is working ("armed"):
    - a physical Escape press stops it immediately;
    - a physical click or keypress pauses it, so the user can take over.
      Just moving the mouse does not: the user keeps their own pointer.
* During each of the agent's mouse actions (a few milliseconds, or one
  drawing) the user's physical mouse is held off, so the two never fight
  over the cursor; a click made then counts as taking over.
  Input that FreeFall injects itself is ignored: Windows flags it as injected.
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Callable

from .actions import KeyParseError, parse_combo

BLOCK_MAX_SECONDS = 20.0  # safety: the user's mouse is never held longer than this


class Hooks:
    def __init__(
        self,
        hotkey: str,
        on_hotkey: Callable[[], None],
        on_escape: Callable[[], None],
        on_user_input: Callable[[str], None],
    ):
        self.hotkey = hotkey
        self.on_hotkey = on_hotkey
        self.on_escape = on_escape
        self.on_user_input = on_user_input
        self.armed = False  # set while the agent is acting
        self.takeover_enabled = True
        self._thread_id = 0
        self._thread: threading.Thread | None = None
        self.error: str | None = None
        self._block_until = 0.0
        self._clicked_while_blocked = False

    def block_mouse(self, on: bool) -> None:
        """Hold off the user's physical mouse during one agent mouse action."""
        if on:
            self._block_until = time.monotonic() + BLOCK_MAX_SECONDS
            return
        self._block_until = 0.0
        if self._clicked_while_blocked:
            self._clicked_while_blocked = False
            if self.armed and self.takeover_enabled:
                threading.Thread(target=self.on_user_input, args=("mouse",), daemon=True).start()

    @property
    def mouse_blocked(self) -> bool:
        return time.monotonic() < self._block_until

    def arm(self, armed: bool) -> None:
        self.armed = armed
        if not armed:
            self._block_until = 0.0

    def start(self) -> None:
        if sys.platform == "darwin":
            from .mac.hooks import run_tap

            self._thread = threading.Thread(target=run_tap, args=(self,), name="freefall-hooks", daemon=True)
            self._thread.start()
            return
        if sys.platform.startswith("linux"):
            from .linux.x11 import session_problem

            if session_problem() and not __import__("os").environ.get("DISPLAY"):
                self.error = session_problem()
                return
            from .linux.hooks import run_record

            self._thread = threading.Thread(target=run_record, args=(self,), name="freefall-hooks", daemon=True)
            self._thread.start()
            return
        if sys.platform != "win32":
            return
        self._thread = threading.Thread(target=self._run, name="freefall-hooks", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if getattr(self, "_linux_record", None):
            from .linux.hooks import stop_record

            stop_record(self)
            return
        loop = getattr(self, "_mac_loop", None)
        if loop is not None:
            import Quartz

            Quartz.CFRunLoopStop(loop)
            return
        if sys.platform == "win32" and self._thread_id:
            import ctypes

            ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT

    # ------------------------------------------------------------------ win32

    def _run(self) -> None:  # pragma: no cover - Windows only
        import ctypes
        from ctypes import wintypes

        from .winput import VK

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        LRESULT = ctypes.c_ssize_t
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = LRESULT
        user32.GetAsyncKeyState.restype = ctypes.c_short
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.c_size_t)]

        class MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.c_size_t)]

        WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
        WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
        CLICKS = {0x0201, 0x0204, 0x0207, 0x020A, 0x020B, 0x020E}
        LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01
        VK_ESCAPE = 0x1B
        MODIFIER_VKS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}
        WM_HOTKEY = 0x0312
        MOD = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
        MOD_NOREPEAT = 0x4000

        self._thread_id = kernel32.GetCurrentThreadId()

        def fire(cb, *args):
            threading.Thread(target=cb, args=args, daemon=True).start()

        @HOOKPROC
        def kb_proc(n_code, w_param, l_param):
            if n_code == 0 and self.mouse_blocked:
                k = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not (k.flags & LLKHF_INJECTED) and k.vkCode != VK_ESCAPE:
                    return 1  # the agent is typing into its window this instant
            if n_code == 0 and self.armed and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                k = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not (k.flags & LLKHF_INJECTED):
                    if k.vkCode == VK_ESCAPE:
                        fire(self.on_escape)
                        return 1  # swallow: Escape is our stop key while working
                    ctrl_alt = (user32.GetAsyncKeyState(0x11) & 0x8000) and (user32.GetAsyncKeyState(0x12) & 0x8000)
                    if self.takeover_enabled and k.vkCode not in MODIFIER_VKS and not ctrl_alt:
                        fire(self.on_user_input, "keyboard")
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        @HOOKPROC
        def mouse_proc(n_code, w_param, l_param):
            if n_code == 0:
                m = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not (m.flags & LLMHF_INJECTED):
                    if self.mouse_blocked:
                        if w_param in CLICKS:
                            self._clicked_while_blocked = True
                        return 1  # swallow: the agent is using the pointer this instant
                    if self.armed and self.takeover_enabled and w_param in CLICKS:
                        fire(self.on_user_input, "mouse")
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        hmod = kernel32.GetModuleHandleW(None)
        kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_proc, hmod, 0)
        ms_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, hmod, 0)
        if not kb_hook or not ms_hook:
            self.error = f"Could not install input hooks (error {ctypes.get_last_error()})."

        hotkey_ok = False
        try:
            mods, key = parse_combo(self.hotkey)
            if key is not None:
                vk = VK.get(key) or (ord(key.upper()) if len(key) == 1 and key.isalnum() else 0)
                flags = MOD_NOREPEAT
                for m in mods:
                    flags |= MOD[m]
                hotkey_ok = bool(vk) and bool(user32.RegisterHotKey(None, 1, flags, vk))
        except KeyParseError:
            pass
        if not hotkey_ok:
            self.error = f"Could not register the hotkey {self.hotkey!r}; it may be in use by another app."

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                fire(self.on_hotkey)
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if hotkey_ok:
            user32.UnregisterHotKey(None, 1)
        for h in (kb_hook, ms_hook):
            if h:
                user32.UnhookWindowsHookEx(h)
