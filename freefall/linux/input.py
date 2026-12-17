"""Mouse and keyboard on Linux (X11) through the XTest extension.

Typing works in any language and keyboard layout: a character that has no key
on the current layout is mapped for a moment onto a spare keycode, typed, and
the keycode is given back (the same trick xdotool uses).
"""

from __future__ import annotations

import shutil
import subprocess
import time

from ..winput import InputDriver
from . import x11

KEYSYMS = {
    "enter": "Return", "escape": "Escape", "tab": "Tab", "backspace": "BackSpace", "delete": "Delete",
    "insert": "Insert", "space": "space", "home": "Home", "end": "End", "pageup": "Prior",
    "pagedown": "Next", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "capslock": "Caps_Lock", "numlock": "Num_Lock", "scrolllock": "Scroll_Lock", "printscreen": "Print",
    "pause": "Pause", "contextmenu": "Menu", "ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L",
    "win": "Super_L", "cmd": "Super_L", "volume_up": "XF86AudioRaiseVolume",
    "volume_down": "XF86AudioLowerVolume", "volume_mute": "XF86AudioMute", "play_pause": "XF86AudioPlay",
    **{f"f{i}": f"F{i}" for i in range(1, 25)},
    "+": "plus", "-": "minus", "=": "equal", ",": "comma", ".": "period", "/": "slash", "\\": "backslash",
    ";": "semicolon", "'": "apostrophe", "`": "grave", "[": "bracketleft", "]": "bracketright",
}
BUTTON_CODES = {"left": 1, "middle": 2, "right": 3, "back": 8, "forward": 9}


def _keysym_for_char(ch: str) -> int:
    from Xlib import XK

    if ch == "\n":
        return XK.string_to_keysym("Return")
    if ch == "\t":
        return XK.string_to_keysym("Tab")
    cp = ord(ch)
    if 0x20 <= cp <= 0x7E or 0xA0 <= cp <= 0xFF:
        return cp  # Latin-1 keysyms are the code points
    return 0x01000000 | cp  # Unicode keysym


class LinuxInputDriver(InputDriver):
    def __init__(self):
        from Xlib.ext import xtest  # noqa: F401  (fail early without python-xlib)

        self.d = x11.display()
        if not self.d.has_extension("XTEST"):
            raise RuntimeError("the X server has no XTEST extension")
        self._buttons: set[str] = set()
        self._held: set[str] = set()
        self._spares: list[int] | None = None

    # -- helpers --
    def _fake(self, kind, detail, **kw) -> None:
        from Xlib.ext import xtest

        x11.mark_injected()  # before the event exists, so the listener never mistakes it for the user's
        xtest.fake_input(self.d, kind, detail, **kw)

    def _sync(self) -> None:
        x11.mark_injected()
        self.d.sync()
        x11.mark_injected()

    def _keycode(self, keysym: int) -> tuple[int, bool]:
        """(keycode, needs shift) for a keysym on the current layout, or (0, False)."""
        for code, index in self.d.keysym_to_keycodes(keysym):
            if index in (0, 1):
                return code, index == 1
        return 0, False

    def _spare_keycodes(self) -> list[int]:
        """Keycodes with nothing on them, to lend to characters the layout lacks."""
        if self._spares is None:
            lo, hi = self.d.display.info.min_keycode, self.d.display.info.max_keycode
            mapping = self.d.get_keyboard_mapping(lo, hi - lo + 1)
            self._spares = [lo + i for i in range(len(mapping) - 1, -1, -1) if not any(mapping[i])][:24] or [hi]
        return self._spares

    def _press(self, code: int, shift: bool) -> None:
        from Xlib import X

        shift_code = self._keycode(0xFFE1)[0] if shift else 0
        if shift_code:
            self._fake(X.KeyPress, shift_code)
        self._fake(X.KeyPress, code)
        self._fake(X.KeyRelease, code)
        if shift_code:
            self._fake(X.KeyRelease, shift_code)

    def _type_run(self, keysyms: list[int]) -> None:
        """Type keysyms; those missing from the layout borrow spare keycodes, many at a time."""
        i = 0
        while i < len(keysyms):
            lent: dict[int, int] = {}  # keysym -> borrowed keycode
            spares = self._spare_keycodes()
            j = i
            while j < len(keysyms):
                ks = keysyms[j]
                if not self._keycode(ks)[0] and ks not in lent:
                    if len(lent) == len(spares):
                        break  # every spare is in use: type what we have, then lend again
                    lent[ks] = spares[len(lent)]
                j += 1
            for ks, code in lent.items():
                self.d.change_keyboard_mapping(code, [(ks,) * 4])
            if lent:
                self.d.sync()
            for ks in keysyms[i:j]:
                code, shift = (lent[ks], False) if ks in lent else self._keycode(ks)
                self._press(code, shift)
            self.d.sync()
            x11.mark_injected()
            if lent:
                time.sleep(0.01)  # let the app read the keys before the mapping changes back
                for code in lent.values():
                    self.d.change_keyboard_mapping(code, [(0,) * 4])
                self.d.sync()
            i = j

    # -- InputDriver --
    def cursor_pos(self) -> tuple[int, int]:
        with x11.lock():
            p = self.d.screen().root.query_pointer()
            return int(p.root_x), int(p.root_y)

    def move(self, x: int, y: int) -> None:
        from Xlib import X

        with x11.lock():
            self._fake(X.MotionNotify, 0, x=int(x), y=int(y))
            self._sync()

    def button(self, button: str, down: bool) -> None:
        from Xlib import X

        with x11.lock():
            self._fake(X.ButtonPress if down else X.ButtonRelease, BUTTON_CODES.get(button, 1))
            self._sync()
        (self._buttons.add if down else self._buttons.discard)(button)

    def wheel(self, clicks_y: int, clicks_x: int) -> None:
        from Xlib import X

        with x11.lock():
            for n, (neg, pos) in ((clicks_y, (4, 5)), (clicks_x, (6, 7))):
                b = pos if n > 0 else neg
                for _ in range(abs(int(n))):
                    self._fake(X.ButtonPress, b)
                    self._fake(X.ButtonRelease, b)
            self._sync()

    def key(self, name: str, down: bool) -> None:
        from Xlib import X, XK

        sym_name = KEYSYMS.get(name, name)
        keysym = XK.string_to_keysym(sym_name)
        if not keysym and len(name) == 1:
            keysym = _keysym_for_char(name)
        with x11.lock():
            code = self._keycode(keysym)[0] if keysym else 0
            if not code:
                raise ValueError(f"no key for {name!r} on this keyboard layout")
            # mark it first: the input listener can see the key before sync() returns
            x11.mark_injected(escape=name == "escape")
            self._fake(X.KeyPress if down else X.KeyRelease, code)
            self.d.sync()
            x11.mark_injected(escape=name == "escape")
        (self._held.add if down else self._held.discard)(name)

    def type_text(self, text: str, chunk_delay: float = 0.0) -> None:
        keysyms = [_keysym_for_char(ch) for ch in text if ch != "\r"]
        with x11.lock():
            for i in range(0, len(keysyms), 40):
                self._type_run(keysyms[i:i + 40])
                if chunk_delay:
                    time.sleep(chunk_delay)

    def clipboard_get(self) -> str | None:
        for cmd in (["xclip", "-selection", "clipboard", "-o"], ["xsel", "--clipboard", "--output"],
                    ["wl-paste", "--no-newline"]):
            if shutil.which(cmd[0]):
                r = subprocess.run(cmd, capture_output=True, timeout=5)
                return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
        return _qt_clipboard()

    def clipboard_set(self, text: str) -> None:
        for cmd in (["xclip", "-selection", "clipboard", "-i"], ["xsel", "--clipboard", "--input"], ["wl-copy"]):
            if shutil.which(cmd[0]):
                # xclip keeps serving the selection from the background until something else takes it
                subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True).communicate(text.encode(), timeout=5)
                return
        _qt_clipboard(text)

    def release_all(self) -> None:
        for b in list(self._buttons):
            try:
                self.button(b, False)
            except Exception:
                pass
        for k in list(self._held):
            try:
                self.key(k, False)
            except Exception:
                pass


def _qt_clipboard(text: str | None = None):
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is None:
            raise RuntimeError
        if text is None:
            return app.clipboard().text()
        app.clipboard().setText(text)
    except Exception:
        if text is None:
            return None
        raise NotImplementedError("install xclip for the clipboard on Linux")
