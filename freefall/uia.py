"""Windows UI Automation: read the screen as a structure, not only as pixels.

Every Windows app exposes an accessibility tree: buttons, fields, menus, list
items and table cells, each with a name, a value and an exact bounding box.
Listing it lets the model act on "button Send" by id instead of guessing pixel
coordinates, read field values without zooming, and fill fields instantly.

All COM work happens on the calling thread (the session's worker thread). An
`Inspector` belongs to one thread; element ids refer to its latest snapshot.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

# Control types worth showing by default (UIA_*ControlTypeId).
CONTROL_NAMES = {
    50000: "button", 50001: "calendar", 50002: "checkbox", 50003: "combobox", 50004: "edit",
    50005: "link", 50006: "image", 50007: "listitem", 50008: "list", 50009: "menu",
    50010: "menubar", 50011: "menuitem", 50012: "progressbar", 50013: "radio",
    50014: "scrollbar", 50015: "slider", 50016: "spinner", 50017: "statusbar", 50018: "tab",
    50019: "tabitem", 50020: "text", 50021: "toolbar", 50022: "tooltip", 50023: "tree",
    50024: "treeitem", 50025: "custom", 50026: "group", 50027: "thumb", 50028: "datagrid",
    50029: "dataitem", 50030: "document", 50031: "splitbutton", 50032: "window",
    50033: "pane", 50034: "header", 50035: "headeritem", 50036: "table", 50037: "titlebar",
    50038: "separator",
}
INTERACTIVE = {
    50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50015, 50016, 50019,
    50024, 50029, 50031, 50035,
}
TEXTUAL = {50020, 50030}  # included when the model searches with a query

ELEMENT_ACTIONS = ("click", "double_click", "right_click", "invoke", "focus", "set_value",
                   "toggle", "select", "expand", "collapse")


@dataclass
class UIElement:
    id: int
    role: str
    name: str
    rect: tuple[int, int, int, int]  # physical: left, top, right, bottom
    value: Optional[str] = None
    focused: bool = False
    enabled: bool = True
    checked: Optional[bool] = None
    password: bool = False
    automation_id: str = ""
    handle: object = field(default=None, repr=False, compare=False)

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2


def format_elements(elements: list[UIElement], to_model, limit: int = 120, header: str = "") -> str:
    """Compact, model-readable listing. `to_model(px, py) -> (x, y)` maps
    physical pixels into screenshot coordinates."""
    lines = [header] if header else []
    shown = 0
    for e in elements:
        if shown >= limit:
            lines.append(f"... {len(elements) - shown} more (use ui_elements with a query to search)")
            break
        x0, y0 = to_model(e.rect[0], e.rect[1])
        x1, y1 = to_model(e.rect[2], e.rect[3])
        parts = [f"#{e.id} {e.role}"]
        if e.name:
            parts.append(f'"{_clip(e.name, 60)}"')
        if e.value is not None and not e.password and e.value != e.name:
            parts.append(f'value="{_clip(e.value, 60)}"')
        if e.password:
            parts.append("(password)")
        if e.checked is not None:
            parts.append("[checked]" if e.checked else "[unchecked]")
        if e.focused:
            parts.append("[focused]")
        if not e.enabled:
            parts.append("[disabled]")
        parts.append(f"@({x0},{y0} {max(x1 - x0, 1)}x{max(y1 - y0, 1)})")
        lines.append(" ".join(parts))
        shown += 1
    return "\n".join(lines)


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


class Inspector:
    """Base / non-Windows inspector: no accessibility data."""

    available = False

    def __init__(self):
        self.elements: dict[int, UIElement] = {}
        self.last_snapshot_s = 0.0
        self.last_error: Optional[str] = None  # why the latest snapshot came back empty

    def snapshot(self, hwnd: int, query: str = "", include_text: bool = False,
                 bounds: Optional[tuple[int, int, int, int]] = None) -> list[UIElement]:
        return []

    def get(self, element_id: int) -> UIElement:
        if element_id not in self.elements:
            raise KeyError(f"No element #{element_id} in the latest list. Call ui_elements again.")
        return self.elements[element_id]

    def act(self, element_id: int, action: str, value: Optional[str] = None) -> str:
        raise RuntimeError("UI Automation is only available on Windows.")

    def current_rect(self, element_id: int) -> tuple[int, int, int, int]:
        return self.get(element_id).rect


last_error: Optional[str] = None  # why UI Automation is unavailable, for diagnostics


def make_inspector() -> Inspector:
    global last_error
    if sys.platform == "win32":
        try:
            return WindowsInspector()
        except Exception as e:  # e.g. comtypes missing or UIA blocked
            last_error = f"{type(e).__name__}: {e}"
            return Inspector()
    last_error = "UI Automation is only available on Windows"
    return Inspector()


if sys.platform == "win32":  # pragma: no cover - Windows only

    class WindowsInspector(Inspector):
        available = True

        PID = dict(
            bounding=30001, control_type=30003, name=30005, has_focus=30008, enabled=30010,
            automation_id=30011, password=30019, offscreen=30022, value=30045, toggle=30086,
        )
        PATTERN = dict(invoke=10000, value=10002, expand=10005, selection_item=10010, toggle=10015)
        TREE_SCOPE_DESCENDANTS = 4

        def __init__(self):
            super().__init__()
            self._local = threading.local()
            self._client()  # fail early if UIA is unavailable

        def _client(self):
            uia = getattr(self._local, "uia", None)
            if uia is not None:
                return uia
            import comtypes
            import comtypes.client

            try:
                comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            except OSError:
                pass  # already initialised on this thread
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as UIA

            uia = comtypes.client.CreateObject(UIA.CUIAutomation._reg_clsid_, interface=UIA.IUIAutomation)
            cache = uia.CreateCacheRequest()
            for pid in self.PID.values():
                cache.AddProperty(pid)
            self._local.uia = uia
            self._local.mod = UIA
            self._local.cache = cache
            self._local.on_screen = uia.CreateNotCondition(uia.CreatePropertyCondition(self.PID["offscreen"], True))
            return uia

        def snapshot(self, hwnd, query="", include_text=False, bounds=None):
            t0 = time.perf_counter()
            uia = self._client()
            cache = self._local.cache
            try:
                root = uia.ElementFromHandle(hwnd)
                arr = root.FindAllBuildCache(self.TREE_SCOPE_DESCENDANTS, self._local.on_screen, cache)
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                self.elements = {}
                return []
            self.last_error = None if arr is not None and arr.Length else "the window exposed no elements"
            wanted = INTERACTIVE | (TEXTUAL if (include_text or query) else set())
            q = query.lower().strip()
            out: list[UIElement] = []
            n = arr.Length
            for i in range(min(n, 5000)):
                try:
                    el = arr.GetElement(i)
                    ct = el.CachedControlType
                    if ct not in wanted:
                        continue
                    r = el.CachedBoundingRectangle
                    rect = (r.left, r.top, r.right, r.bottom)
                    if r.right - r.left < 2 or r.bottom - r.top < 2:
                        continue
                    if bounds and (r.right <= bounds[0] or r.left >= bounds[2] or r.bottom <= bounds[1] or r.top >= bounds[3]):
                        continue
                    name = el.CachedName or ""
                    password = bool(el.CachedIsPassword)
                    value = None
                    if ct in (50003, 50004, 50015, 50016) and not password:
                        try:
                            v = el.GetCachedPropertyValue(self.PID["value"])
                            value = v if isinstance(v, str) else None
                        except Exception:
                            value = None
                    checked = None
                    if ct in (50002, 50013):
                        try:
                            ts = el.GetCachedPropertyValue(self.PID["toggle"])
                            checked = None if ts is None or not isinstance(ts, int) else ts == 1
                        except Exception:
                            pass
                    if q and q not in name.lower() and q not in (value or "").lower():
                        continue
                    out.append(UIElement(
                        id=len(out) + 1, role=CONTROL_NAMES.get(ct, "element"), name=name, rect=rect,
                        value=value, focused=bool(el.CachedHasKeyboardFocus), enabled=bool(el.CachedIsEnabled),
                        checked=checked, password=password, automation_id=el.CachedAutomationId or "", handle=el,
                    ))
                except Exception:
                    continue
            self.elements = {e.id: e for e in out}
            self.last_snapshot_s = time.perf_counter() - t0
            return out

        def _pattern(self, el, name: str, iface):
            p = el.handle.GetCurrentPattern(self.PATTERN[name])
            if not p:
                raise RuntimeError(f"#{el.id} {el.role} does not support {name}")
            return p.QueryInterface(iface)

        def current_rect(self, element_id):
            el = self.get(element_id)
            try:
                r = el.handle.CurrentBoundingRectangle
                return (r.left, r.top, r.right, r.bottom)
            except Exception:
                raise KeyError(f"Element #{element_id} no longer exists. Call ui_elements again.") from None

        def act(self, element_id, action, value=None):
            el = self.get(element_id)
            UIA = self._local.mod
            try:
                if action == "invoke":
                    self._pattern(el, "invoke", UIA.IUIAutomationInvokePattern).Invoke()
                elif action == "set_value":
                    if el.password:
                        raise RuntimeError("Refusing to type into a password field; ask the user to do it.")
                    self._pattern(el, "value", UIA.IUIAutomationValuePattern).SetValue(value or "")
                elif action == "focus":
                    el.handle.SetFocus()
                elif action == "toggle":
                    self._pattern(el, "toggle", UIA.IUIAutomationTogglePattern).Toggle()
                elif action == "select":
                    self._pattern(el, "selection_item", UIA.IUIAutomationSelectionItemPattern).Select()
                elif action == "expand":
                    self._pattern(el, "expand", UIA.IUIAutomationExpandCollapsePattern).Expand()
                elif action == "collapse":
                    self._pattern(el, "expand", UIA.IUIAutomationExpandCollapsePattern).Collapse()
                else:
                    raise RuntimeError(f"unsupported element action {action}")
            except Exception as e:
                if isinstance(e, (RuntimeError, KeyError)):
                    raise
                raise RuntimeError(f"{action} on #{element_id} failed: {e}") from None
            return f"{action} on #{element_id} {el.role} \"{_clip(el.name, 40)}\" done."
