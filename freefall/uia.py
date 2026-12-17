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
                   "toggle", "select", "expand", "collapse", "scroll_into_view")

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe",
            "arc.exe", "iexplore.exe", "chromium.exe", "thorium.exe", "librewolf.exe", "waterfox.exe",
            # macOS executables
            "safari", "google chrome", "firefox", "microsoft edge", "arc", "brave browser", "opera", "vivaldi",
            "chromium", "zen",
            # Linux executables
            "firefox-bin", "firefox-esr", "chrome", "google-chrome", "google-chrome-stable", "chromium-browser",
            "brave", "brave-browser", "microsoft-edge", "msedge", "vivaldi-bin", "opera", "librewolf"}


def is_browser(process: str) -> bool:
    return (process or "").lower() in BROWSERS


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


def _inside(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] >= b[0] - 1 and a[1] >= b[1] - 1 and a[2] <= b[2] + 1 and a[3] <= b[3] + 1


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
        self.last_path: Optional[str] = None  # which method produced the latest snapshot

    def snapshot(self, hwnd: int, query: str = "", include_text: bool = False,
                 bounds: Optional[tuple[int, int, int, int]] = None) -> list[UIElement]:
        return []

    def get(self, element_id: int) -> UIElement:
        if element_id not in self.elements:
            raise KeyError(f"No element #{element_id} in the latest list. Call ui_elements again.")
        return self.elements[element_id]

    def read_page(self, hwnd: int, mode: str = "interactive", query: str = "", limit_chars: int = 12000) -> str:
        """A web page (or any document) in the window, as compact text with element ids."""
        return ""

    def page_info(self, hwnd: int) -> tuple[str, str]:
        """(title, url) of the window's main document, or ("", "")."""
        return "", ""

    def act(self, element_id: int, action: str, value: Optional[str] = None) -> str:
        raise RuntimeError("UI Automation is only available on Windows.")

    def current_rect(self, element_id: int) -> tuple[int, int, int, int]:
        return self.get(element_id).rect

    def focused_text(self):
        """A reader for the text of the focused field or document (a callable returning its
        length), or None when the app does not expose it."""
        return None


last_error: Optional[str] = None  # why UI Automation is unavailable, for diagnostics


def make_inspector() -> Inspector:
    global last_error
    if sys.platform == "win32":
        try:
            return WindowsInspector()
        except Exception as e:  # e.g. comtypes missing or UIA blocked
            last_error = f"{type(e).__name__}: {e}"
            return Inspector()
    if sys.platform == "darwin":
        try:
            from .mac.ax import MacInspector, trusted

            if not trusted():
                last_error = ("FreeFall needs the Accessibility permission (System Settings, Privacy & "
                              "Security, Accessibility)")
            return MacInspector()
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            return Inspector()
    if sys.platform.startswith("linux"):
        try:
            from .linux.atspi import LinuxInspector, available

            problem = available()
            if problem:
                last_error = f"AT-SPI: {problem}"
                return Inspector()
            return LinuxInspector()
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            return Inspector()
    last_error = "Accessibility is only available on Windows, macOS and Linux"
    return Inspector()


if sys.platform == "win32":  # pragma: no cover - Windows only

    class WindowsInspector(Inspector):
        available = True

        PID = dict(
            bounding=30001, control_type=30003, name=30005, has_focus=30008, enabled=30010,
            automation_id=30011, password=30019, offscreen=30022, value=30045, toggle=30086,
            localized_type=30004, heading_level=30173,
        )
        PATTERN = dict(invoke=10000, value=10002, expand=10005, selection_item=10010, toggle=10015,
                       scroll_item=10017, text=10014)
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
            return uia

        def focused_text(self):
            try:
                uia = self._client()
                mod = self._local.mod
                el = uia.GetFocusedElement()
                pat = el.GetCurrentPattern(self.PATTERN["text"])
                if not pat:
                    return None
                tp = pat.QueryInterface(mod.IUIAutomationTextPattern)
                tp.DocumentRange.GetText(-1)  # readable?
            except Exception:
                return None

            def length() -> int:
                try:
                    return len(tp.DocumentRange.GetText(-1))
                except Exception:
                    return -1
            return length

        def snapshot(self, hwnd, query="", include_text=False, bounds=None):
            """List elements, trying three ways in order (fast cached query,
            plain query, tree walk); records which worked in `last_path`."""
            t0 = time.perf_counter()
            uia = self._client()
            errors: list[str] = []
            self.last_path = None
            try:
                root = uia.ElementFromHandle(hwnd)
            except Exception as e:
                self.last_error = f"ElementFromHandle: {type(e).__name__}: {e}"
                self.elements = {}
                return []
            found = None
            for path, fetch in (("cached", self._fetch_cached), ("plain", self._fetch_plain), ("walk", self._fetch_walk)):
                try:
                    items = fetch(uia, root)
                except Exception as e:
                    errors.append(f"{path}: {type(e).__name__}: {e}")
                    continue
                if items:
                    found = items
                    self.last_path = path
                    break
                errors.append(f"{path}: no elements")
            self.last_error = None if found else "; ".join(errors)
            out = self._build(found or [], query, include_text, bounds)
            self.elements = {e.id: e for e in out}
            self.last_snapshot_s = time.perf_counter() - t0
            return out


        # -- web pages and documents -------------------------------------------------

        def _documents(self, uia, hwnd):
            """The window's document elements (the page in a browser), largest first."""
            root = uia.ElementFromHandle(hwnd)
            cond = uia.CreatePropertyCondition(self.PID["control_type"], 50030)
            arr = root.FindAllBuildCache(self.TREE_SCOPE_DESCENDANTS, cond, self._local.cache)
            docs = [arr.GetElement(i) for i in range(arr.Length)] if arr is not None else []
            def area(d):
                r = d.CachedBoundingRectangle
                return (r.right - r.left) * (r.bottom - r.top)
            docs = [d for d in docs if area(d) > 0]
            return sorted(docs, key=area, reverse=True)

        def page_info(self, hwnd):
            try:
                docs = self._documents(self._client(), hwnd)
            except Exception:
                return "", ""
            if not docs:
                return "", ""
            d = docs[0]
            try:
                url = d.GetCachedPropertyValue(self.PID["value"]) or ""
            except Exception:
                url = ""
            return d.CachedName or "", url if isinstance(url, str) else ""

        def read_page(self, hwnd, mode="interactive", query="", limit_chars=12000):
            t0 = time.perf_counter()
            uia = self._client()
            docs = []
            for attempt in range(3):  # a browser builds its accessibility tree on the first request
                try:
                    docs = self._documents(uia, hwnd)
                except Exception as e:
                    self.last_error = f"{type(e).__name__}: {e}"
                if docs:
                    break
                time.sleep(0.25)
            if not docs:
                return ""
            doc = docs[0]
            title = doc.CachedName or ""
            try:
                url = doc.GetCachedPropertyValue(self.PID["value"]) or ""
            except Exception:
                url = ""
            vr = doc.CachedBoundingRectangle
            view = (vr.left, vr.top, vr.right, vr.bottom)
            if mode == "text":
                text = self._document_text(doc, limit_chars)
                self.last_snapshot_s = time.perf_counter() - t0
                return f'Page "{title}" {url}\n{text}'
            arr = doc.FindAllBuildCache(self.TREE_SCOPE_DESCENDANTS, uia.CreateTrueCondition(), self._local.cache)
            items = [arr.GetElement(i) for i in range(min(arr.Length, 8000))] if arr is not None else []
            q = query.lower().strip()
            lines = [f'Page "{_clip(title, 80)}" {url}'.rstrip()]
            elements: list[UIElement] = []
            used = len(lines[0])
            last_box = None
            for el in items:
                try:
                    ct = el.CachedControlType
                    name = el.CachedName or ""
                    r = el.CachedBoundingRectangle
                    rect = (r.left, r.top, r.right, r.bottom)
                    try:
                        level = el.GetCachedPropertyValue(self.PID["heading_level"])
                    except Exception:
                        level = 0
                    heading = isinstance(level, int) and 80051 <= level <= 80059  # HeadingLevel1..9
                    interactive = ct in INTERACTIVE
                    if not (interactive or heading or (mode == "all" and ct == 50020 and name)):
                        continue
                    if r.right - r.left < 1 or r.bottom - r.top < 1:
                        continue  # hidden
                    if ct == 50020 and last_box and _inside(rect, last_box):
                        continue  # the label inside a link or button just listed
                    password = bool(el.CachedIsPassword)
                    value = None
                    if ct in (50003, 50004, 50015, 50016) and not password:
                        try:
                            v = el.GetCachedPropertyValue(self.PID["value"])
                            value = v if isinstance(v, str) else None
                        except Exception:
                            pass
                    if q and q not in name.lower() and q not in (value or "").lower():
                        continue
                    where = "" if r.bottom > view[1] and r.top < view[3] else (" (above)" if r.bottom <= view[1] else " (below)")
                    if heading:
                        line = f"{'#' * (level - 80050)} {_clip(name, 120)}{where}"
                    elif ct == 50020:
                        line = _clip(name, 300)
                    else:
                        e = UIElement(id=len(elements) + 1,
                                      role=CONTROL_NAMES.get(ct, "element"), name=name, rect=rect, value=value,
                                      focused=bool(el.CachedHasKeyboardFocus), enabled=bool(el.CachedIsEnabled),
                                      password=password, handle=el)
                        elements.append(e)
                        parts = [f"#{e.id} {e.role}"]
                        if name:
                            parts.append(f'"{_clip(name, 80)}"')
                        if value is not None and value != name:
                            parts.append(f'value="{_clip(value, 60)}"')
                        if password:
                            parts.append("(password)")
                        if e.focused:
                            parts.append("[focused]")
                        if not e.enabled:
                            parts.append("[disabled]")
                        line = " ".join(parts) + where
                        last_box = rect
                    if used + len(line) > limit_chars:
                        lines.append("... (page continues; use a query, or mode=\"text\" for the text)")
                        break
                    lines.append(line)
                    used += len(line) + 1
                except Exception:
                    continue
            self.elements = {e.id: e for e in elements}
            self.last_snapshot_s = time.perf_counter() - t0
            self.last_path = "page"
            return "\n".join(lines)

        def _document_text(self, doc, limit_chars):
            UIA = self._local.mod
            try:
                tp = doc.GetCurrentPattern(self.PATTERN["text"]).QueryInterface(UIA.IUIAutomationTextPattern)
                return tp.DocumentRange.GetText(limit_chars) or ""
            except Exception:
                # no text pattern: join the names of the text nodes
                uia = self._client()
                cond = uia.CreatePropertyCondition(self.PID["control_type"], 50020)
                arr = doc.FindAllBuildCache(self.TREE_SCOPE_DESCENDANTS, cond, self._local.cache)
                parts = [arr.GetElement(i).CachedName for i in range(arr.Length)] if arr is not None else []
                return "\n".join(p for p in parts if p)[:limit_chars]

        # -- three ways to read the tree; each yields (element, cached?) pairs --

        def _fetch_cached(self, uia, root):
            arr = root.FindAllBuildCache(self.TREE_SCOPE_DESCENDANTS, uia.CreateTrueCondition(), self._local.cache)
            return [(arr.GetElement(i), True) for i in range(min(arr.Length, 5000))] if arr is not None else []

        def _fetch_plain(self, uia, root):
            arr = root.FindAll(self.TREE_SCOPE_DESCENDANTS, uia.CreateTrueCondition())
            return [(arr.GetElement(i), False) for i in range(min(arr.Length, 5000))] if arr is not None else []

        def _fetch_walk(self, uia, root):
            walker = uia.ControlViewWalker
            out, stack = [], [root]
            while stack and len(out) < 3000:
                node = stack.pop()
                child = walker.GetFirstChildElement(node)
                while child:
                    out.append((child, False))
                    stack.append(child)
                    child = walker.GetNextSiblingElement(child)
            return out

        def _build(self, items, query, include_text, bounds):
            wanted = INTERACTIVE | (TEXTUAL if (include_text or query) else set())
            q = query.lower().strip()
            out: list[UIElement] = []
            for el, cached in items:
                try:
                    pre = "Cached" if cached else "Current"
                    get = lambda prop: getattr(el, pre + prop)  # noqa: E731
                    getv = el.GetCachedPropertyValue if cached else el.GetCurrentPropertyValue
                    ct = get("ControlType")
                    if ct not in wanted or get("IsOffscreen"):
                        continue
                    r = get("BoundingRectangle")
                    rect = (r.left, r.top, r.right, r.bottom)
                    if r.right - r.left < 2 or r.bottom - r.top < 2:
                        continue
                    if bounds and (r.right <= bounds[0] or r.left >= bounds[2] or r.bottom <= bounds[1] or r.top >= bounds[3]):
                        continue
                    name = get("Name") or ""
                    password = bool(get("IsPassword"))
                    value = None
                    if ct in (50003, 50004, 50015, 50016) and not password:
                        try:
                            v = getv(self.PID["value"])
                            value = v if isinstance(v, str) else None
                        except Exception:
                            value = None
                    checked = None
                    if ct in (50002, 50013):
                        try:
                            ts = getv(self.PID["toggle"])
                            checked = None if ts is None or not isinstance(ts, int) else ts == 1
                        except Exception:
                            pass
                    if q and q not in name.lower() and q not in (value or "").lower():
                        continue
                    out.append(UIElement(
                        id=len(out) + 1, role=CONTROL_NAMES.get(ct, "element"), name=name, rect=rect,
                        value=value, focused=bool(get("HasKeyboardFocus")), enabled=bool(get("IsEnabled")),
                        checked=checked, password=password, automation_id=get("AutomationId") or "", handle=el,
                    ))
                except Exception:
                    continue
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
                elif action == "scroll_into_view":
                    self._pattern(el, "scroll_item", UIA.IUIAutomationScrollItemPattern).ScrollIntoView()
                else:
                    raise RuntimeError(f"unsupported element action {action}")
            except Exception as e:
                if isinstance(e, (RuntimeError, KeyError)):
                    raise
                raise RuntimeError(f"{action} on #{element_id} failed: {e}") from None
            return f"{action} on #{element_id} {el.role} \"{_clip(el.name, 40)}\" done."
