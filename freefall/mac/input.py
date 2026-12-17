"""Mouse and keyboard on macOS with Quartz events (pyobjc).

Coordinates are global display points (what Quartz uses), which is what the
screenshot geometry maps to on macOS. Every event FreeFall posts carries a tag
in its user-data field, so the input watcher can tell them from the user's.
"""

from __future__ import annotations

import time

from ..winput import INJECTED_TAG, InputDriver

# ANSI virtual key codes (Carbon kVK_*)
KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
    "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34,
    "p": 35, "enter": 36, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44,
    "n": 45, "m": 46, ".": 47, "tab": 48, "space": 49, "`": 50, "backspace": 51, "escape": 53,
    "cmd": 55, "shift": 56, "capslock": 57, "alt": 58, "ctrl": 59, "f17": 64, "volume_up": 72,
    "volume_down": 73, "volume_mute": 74, "f18": 79, "f19": 80, "f20": 90, "f5": 96, "f6": 97, "f7": 98,
    "f3": 99, "f8": 100, "f9": 101, "f11": 103, "f13": 105, "f16": 106, "f14": 107, "f10": 109,
    "f12": 111, "f15": 113, "insert": 114, "home": 115, "pageup": 116, "delete": 117, "f4": 118,
    "end": 119, "f2": 120, "pagedown": 121, "f1": 122, "left": 123, "right": 124, "down": 125, "up": 126,
}
MOD_FLAGS = {"shift": 1 << 17, "ctrl": 1 << 18, "alt": 1 << 19, "cmd": 1 << 20}
SHIFTED = {"!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
           "_": "-", "+": "=", "{": "[", "}": "]", "|": "\\", ":": ";", '"': "'", "<": ",", ">": ".", "?": "/",
           "~": "`"}


class MacInputDriver(InputDriver):
    def __init__(self):
        import Quartz  # noqa: F401  (fail early if pyobjc is missing)

        self._held_mods: set[str] = set()
        self._buttons: set[str] = set()

    # -- helpers --
    def _post(self, event) -> None:
        import Quartz

        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGEventSourceUserData, INJECTED_TAG)
        flags = 0
        for m in self._held_mods:
            flags |= MOD_FLAGS[m]
        if flags:
            Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)

    def _mouse(self, kind: int, x: float, y: float, button: int = 0, clicks: int = 1):
        import Quartz

        e = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), button)
        if clicks > 1:
            Quartz.CGEventSetIntegerValueField(e, Quartz.kCGMouseEventClickState, clicks)
        self._post(e)

    # -- InputDriver --
    def cursor_pos(self) -> tuple[int, int]:
        import Quartz

        p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
        return int(round(p.x)), int(round(p.y))

    def move(self, x: int, y: int) -> None:
        import Quartz

        if "left" in self._buttons:
            kind = Quartz.kCGEventLeftMouseDragged
        elif "right" in self._buttons:
            kind = Quartz.kCGEventRightMouseDragged
        else:
            kind = Quartz.kCGEventMouseMoved
        self._mouse(kind, x, y, Quartz.kCGMouseButtonRight if "right" in self._buttons else Quartz.kCGMouseButtonLeft)

    def button(self, button: str, down: bool) -> None:
        import Quartz

        x, y = self.cursor_pos()
        kinds = {
            "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft),
            "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight),
        }
        dn, up, btn = kinds.get(button, (Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp,
                                         Quartz.kCGMouseButtonCenter))
        self._mouse(dn if down else up, x, y, btn)
        (self._buttons.add if down else self._buttons.discard)(button)

    def click(self, button: str = "left", count: int = 1) -> None:
        import Quartz

        x, y = self.cursor_pos()
        kinds = {
            "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft),
            "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight),
        }
        dn, up, btn = kinds.get(button, kinds["left"])
        for i in range(1, count + 1):  # macOS counts multi-clicks through the click state
            self._mouse(dn, x, y, btn, i)
            time.sleep(0.01)
            self._mouse(up, x, y, btn, i)
            time.sleep(0.03)

    def wheel(self, clicks_y: int, clicks_x: int) -> None:
        import Quartz

        e = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 2, -int(clicks_y), -int(clicks_x))
        self._post(e)

    def key(self, name: str, down: bool) -> None:
        import Quartz

        code = KEYCODES.get(name)
        if code is None and len(name) == 1:
            code = KEYCODES.get(name.lower(), KEYCODES.get(SHIFTED.get(name, "")))
        if code is None:
            raise ValueError(f"no macOS key for {name!r}")
        if name in MOD_FLAGS:
            (self._held_mods.add if down else self._held_mods.discard)(name)
        self._post(Quartz.CGEventCreateKeyboardEvent(None, code, down))

    def type_text(self, text: str, chunk_delay: float = 0.0) -> None:
        import Quartz

        held, self._held_mods = self._held_mods, set()  # typed text never carries modifiers
        try:
            units = text.encode("utf-16-le")
            # macOS takes up to 20 UTF-16 units per event
            i = 0
            while i < len(units):
                chunk = units[i:i + 40].decode("utf-16-le", errors="ignore")
                n = len(chunk.encode("utf-16-le")) // 2
                for down in (True, False):
                    e = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                    Quartz.CGEventKeyboardSetUnicodeString(e, n, chunk)
                    self._post(e)
                i += max(n, 1) * 2
                if chunk_delay:
                    time.sleep(chunk_delay)
        finally:
            self._held_mods = held

    def clipboard_get(self) -> str | None:
        from AppKit import NSPasteboard, NSPasteboardTypeString

        return NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString)

    def clipboard_set(self, text: str) -> None:
        from AppKit import NSPasteboard, NSPasteboardTypeString

        pb = NSPasteboard.generalPasteboard()
        pb.clearContents()
        pb.setString_forType_(text, NSPasteboardTypeString)

    def release_all(self) -> None:
        for b in list(self._buttons):
            try:
                self.button(b, False)
            except Exception:
                pass
        for m in list(self._held_mods):
            try:
                self.key(m, False)
            except Exception:
                pass
