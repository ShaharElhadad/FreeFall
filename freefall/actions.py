"""Provider-neutral actions and key-name parsing.

Each AI backend turns its native tool calls into `Action`s; the executor runs
them. Coordinates on an Action are in *model* (screenshot) space.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Optional

IS_MAC = sys.platform == "darwin"

# Canonical key names understood by the input drivers. On macOS the main
# shortcut modifier is "cmd" (and "win"/"super" mean it too).
MODIFIERS = {"ctrl", "alt", "shift", "win", "cmd"} if IS_MAC else {"ctrl", "alt", "shift", "win"}

_ALIASES = {
    # modifiers
    "control": "ctrl", "ctl": "ctrl", "lctrl": "ctrl", "rctrl": "ctrl",
    "option": "alt", "opt": "alt", "menu": "alt", "lalt": "alt", "ralt": "alt", "altgr": "alt",
    "lshift": "shift", "rshift": "shift",
    "super": "win", "windows": "win", "meta": "win", "lwin": "win", "rwin": "win", "start": "win",
    # Models trained on macOS sometimes say cmd; on Windows the intent is ctrl.
    "cmd": "ctrl", "command": "ctrl",
    # named keys
    "return": "enter", "kp_enter": "enter", "newline": "enter",
    "esc": "escape",
    "bksp": "backspace", "back_space": "backspace", "back": "backspace",
    "del": "delete",
    "ins": "insert",
    "spacebar": "space", " ": "space",
    "pgup": "pageup", "page_up": "pageup", "prior": "pageup",
    "pgdn": "pagedown", "page_down": "pagedown", "next": "pagedown",
    "arrowup": "up", "arrow_up": "up", "uparrow": "up",
    "arrowdown": "down", "arrow_down": "down", "downarrow": "down",
    "arrowleft": "left", "arrow_left": "left", "leftarrow": "left",
    "arrowright": "right", "arrow_right": "right", "rightarrow": "right",
    "caps_lock": "capslock", "caps": "capslock",
    "num_lock": "numlock", "scroll_lock": "scrolllock",
    "print": "printscreen", "prtsc": "printscreen", "print_screen": "printscreen", "snapshot": "printscreen",
    "apps": "contextmenu", "context_menu": "contextmenu",
    "plus": "+", "minus": "-", "equal": "=", "equals": "=",
    "comma": ",", "period": ".", "slash": "/", "backslash": "\\",
    "semicolon": ";", "apostrophe": "'", "quote": "'", "grave": "`", "backtick": "`",
    "bracketleft": "[", "bracketright": "]",
    "volumeup": "volume_up", "audiovolumeup": "volume_up", "xf86audioraisevolume": "volume_up",
    "volumedown": "volume_down", "audiovolumedown": "volume_down", "xf86audiolowervolume": "volume_down",
    "volumemute": "volume_mute", "audiomute": "volume_mute", "xf86audiomute": "volume_mute",
    "mediaplaypause": "play_pause", "audioplay": "play_pause", "xf86audioplay": "play_pause",
}

if IS_MAC:
    _ALIASES.update({"cmd": "cmd", "command": "cmd", "super": "cmd", "windows": "cmd", "meta": "cmd",
                     "lwin": "cmd", "rwin": "cmd", "start": "cmd", "win": "cmd"})

NAMED_KEYS = {
    "enter", "escape", "tab", "backspace", "delete", "insert", "space",
    "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
    "capslock", "numlock", "scrolllock", "printscreen", "pause", "contextmenu",
    "volume_up", "volume_down", "volume_mute", "play_pause",
    *(f"f{i}" for i in range(1, 25)),
}


class KeyParseError(ValueError):
    pass


def normalize_key(name: str) -> str:
    raw = name.strip()
    if not raw:
        raise KeyParseError("empty key name")
    if len(raw) == 1:
        return raw.lower() if raw.isalpha() else _ALIASES.get(raw, raw)
    k = raw.lower().replace("-", "_")
    k = _ALIASES.get(k, _ALIASES.get(k.replace("_", ""), k))
    if k in MODIFIERS or k in NAMED_KEYS or len(k) == 1:
        return k
    if k.startswith("kp_") and len(k) == 4:  # kp_0 .. kp_9
        return k[3]
    raise KeyParseError(f"unknown key: {name!r}")


def parse_combo(combo: str | list[str]) -> tuple[list[str], str | None]:
    """'ctrl+shift+s' -> (['ctrl', 'shift'], 's'). A bare modifier is allowed."""
    if isinstance(combo, str):
        s = combo.strip()
        if s == "+":
            parts = ["+"]
        else:
            # keep a literal trailing '+' as the key: "ctrl++"
            parts = [p for p in s.split("+") if p != ""]
            if s.endswith("++"):
                parts.append("+")
    else:
        parts = list(combo)
    if not parts:
        raise KeyParseError("empty key combination")
    keys = [normalize_key(p) for p in parts]
    mods = [k for k in keys if k in MODIFIERS]
    others = [k for k in keys if k not in MODIFIERS]
    if len(others) > 1:
        raise KeyParseError(f"more than one non-modifier key in {combo!r}")
    # preserve order, drop duplicates
    seen: list[str] = []
    for m in mods:
        if m not in seen:
            seen.append(m)
    return seen, (others[0] if others else None)


@dataclass
class Action:
    """One primitive UI action. Coordinates are in model space."""

    kind: str
    # kinds: click, double_click, triple_click, mouse_down, mouse_up, move, drag,
    #        scroll, key, hold_key, type, wait, screenshot, zoom, cursor_position,
    #        path (draw_path tool), paste (paste_text tool),
    #        ui_list (ui_elements tool), element (element_action tool)
    x: Optional[float] = None
    y: Optional[float] = None
    button: str = "left"  # left | right | middle | back | forward
    path: list[tuple[float, float]] = field(default_factory=list)  # drag
    modifiers: list[str] = field(default_factory=list)  # held during mouse actions
    combo: Optional[str] = None  # key / hold_key, e.g. "ctrl+s"
    text: Optional[str] = None  # type
    repeat: int = 1
    scroll_x: int = 0  # wheel clicks, + = right
    scroll_y: int = 0  # wheel clicks, + = down
    duration: float = 0.0  # wait / hold_key seconds
    region: Optional[tuple[float, float, float, float]] = None  # zoom
    strokes: list[list[tuple[float, float]]] = field(default_factory=list)  # path
    closed: list[bool] = field(default_factory=list)  # path, per stroke
    smooth: bool = False  # path
    element_id: Optional[int] = None  # element
    element_action: str = ""  # element: click, invoke, set_value, ...
    # trace (trace_shape tool) / shape (draw_shape tool)
    file: Optional[str] = None  # trace: image or SVG file, or "attachment N"
    detail: str = "medium"  # trace: low | medium | high
    shape_id: Optional[int] = None  # shape: a traced shape
    svg: Optional[str] = None  # shape: SVG document or path data
    box: Optional[tuple[float, float, float, float]] = None  # shape: target box, model coordinates
    keep_aspect: bool = True
    marks: list = field(default_factory=list)  # annotate: on-screen text, arrows, circles
    clear: bool = False  # annotate: remove earlier marks first

    @property
    def has_point(self) -> bool:
        return self.x is not None and self.y is not None

    def describe(self) -> str:
        """Short, human-readable label for the overlay and the action log."""
        at = f" at ({int(self.x)}, {int(self.y)})" if self.has_point else ""
        mods = "+".join(self.modifiers) + "+" if self.modifiers else ""
        k = self.kind
        if k in ("click", "double_click", "triple_click"):
            name = {"click": "Click", "double_click": "Double-click", "triple_click": "Triple-click"}[k]
            btn = "" if self.button == "left" else f" ({self.button})"
            return f"{mods}{name}{btn}{at}"
        if k == "type":
            t = self.text or ""
            return f'Type "{t[:40]}{"…" if len(t) > 40 else ""}"'
        if k == "key":
            rep = f" ×{self.repeat}" if self.repeat > 1 else ""
            return f"Press {self.combo}{rep}"
        if k == "hold_key":
            return f"Hold {self.combo} for {self.duration:g}s"
        if k == "scroll":
            parts = []
            if self.scroll_y:
                parts.append(f"{'down' if self.scroll_y > 0 else 'up'} {abs(self.scroll_y)}")
            if self.scroll_x:
                parts.append(f"{'right' if self.scroll_x > 0 else 'left'} {abs(self.scroll_x)}")
            return f"Scroll {' '.join(parts) or '0'}{at}"
        if k == "drag":
            return f"Drag {len(self.path)} points"
        if k == "path":
            n = sum(len(st) for st in self.strokes)
            return f"Draw {len(self.strokes)} stroke{'s' if len(self.strokes) != 1 else ''} ({n} points)"
        if k == "ui_list":
            return f'List UI elements{" matching " + repr(self.text) if self.text else ""}'
        if k == "element":
            extra = f' "{(self.text or "")[:30]}"' if self.element_action == "set_value" else ""
            return f"{self.element_action.replace('_', ' ').capitalize()} element #{self.element_id}{extra}"
        if k == "paste":
            t = self.text or ""
            return f"Paste {len(t)} characters"
        if k == "annotate":
            texts = [m.get("text", "") for m in self.marks if m.get("kind") == "text"]
            return f"Show on screen: {texts[0][:50]}" if texts else "Mark the screen"
        if k == "read_page":
            return f"Read the page{' (' + self.detail + ')' if self.detail and self.detail != 'interactive' else ''}"
        if k == "navigate":
            return f"Open {(self.text or '')[:60]}"
        if k == "trace":
            return f"Trace shape from {self.file or 'the screen'}"
        if k == "shape":
            return f"Draw shape #{self.shape_id}" if self.shape_id else "Draw SVG shape"
        if k == "move":
            return f"Move pointer{at}"
        if k == "wait":
            return f"Wait {self.duration:g}s"
        if k == "screenshot":
            return "Look at the screen"
        if k == "zoom":
            return "Zoom in"
        if k == "cursor_position":
            return "Check pointer position"
        if k in ("mouse_down", "mouse_up"):
            return f"{'Press' if k == 'mouse_down' else 'Release'} {self.button} button"
        return k
