"""Apps and web pages on macOS through the Accessibility API (AXUIElement).

The same model as Windows UI Automation: a snapshot lists the controls of the
frontmost app's focused window with ids, names, values and boxes (in global
display points), `act` presses, fills, focuses or scrolls them, and
`read_page` reads a browser page (its AXWebArea) as text.

The app needs the Accessibility permission (System Settings, Privacy &
Security, Accessibility); `trusted()` checks it.
"""

from __future__ import annotations

import time
from typing import Optional

from ..uia import Inspector, UIElement, _clip, _inside

# AX roles -> FreeFall's role names (shared with Windows)
ROLES = {
    "AXButton": "button", "AXTextField": "edit", "AXTextArea": "edit", "AXSearchField": "edit",
    "AXSecureTextField": "edit", "AXComboBox": "combobox", "AXPopUpButton": "combobox", "AXCheckBox": "checkbox",
    "AXRadioButton": "radio", "AXLink": "link", "AXMenuItem": "menuitem", "AXMenuBarItem": "menuitem",
    "AXMenuButton": "button", "AXTab": "tabitem", "AXRow": "listitem", "AXCell": "dataitem",
    "AXSlider": "slider", "AXIncrementor": "spinner", "AXDisclosureTriangle": "treeitem",
    "AXStaticText": "text", "AXHeading": "header", "AXImage": "image", "AXWebArea": "document",
}
INTERACTIVE = {"AXButton", "AXTextField", "AXTextArea", "AXSearchField", "AXSecureTextField", "AXComboBox",
               "AXPopUpButton", "AXCheckBox", "AXRadioButton", "AXLink", "AXMenuItem", "AXMenuButton", "AXTab",
               "AXRow", "AXCell", "AXSlider", "AXIncrementor", "AXDisclosureTriangle"}
FIELDS = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"}
MAX_NODES = 6000


def trusted(prompt: bool = False) -> bool:
    """Whether FreeFall may read and control other apps (optionally ask macOS to prompt)."""
    try:
        from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt

        return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: prompt}))
    except Exception:
        return False


def _attr(el, name: str):
    from ApplicationServices import AXUIElementCopyAttributeValue

    err, value = AXUIElementCopyAttributeValue(el, name, None)
    return value if err == 0 else None


def _frame(el) -> Optional[tuple[int, int, int, int]]:
    from ApplicationServices import AXValueGetValue, kAXValueCGPointType, kAXValueCGSizeType

    pos, size = _attr(el, "AXPosition"), _attr(el, "AXSize")
    if pos is None or size is None:
        return None
    ok1, p = AXValueGetValue(pos, kAXValueCGPointType, None)
    ok2, s = AXValueGetValue(size, kAXValueCGSizeType, None)
    if not (ok1 and ok2):
        return None
    return int(p.x), int(p.y), int(p.x + s.width), int(p.y + s.height)


def _name(el, role: str) -> str:
    for a in ("AXTitle", "AXDescription", "AXLabel"):
        v = _attr(el, a)
        if isinstance(v, str) and v.strip():
            return v.strip()
    if role in ("AXStaticText", "AXHeading"):
        v = _attr(el, "AXValue")
        if isinstance(v, str):
            return v.strip()
    title_el = _attr(el, "AXTitleUIElement")
    if title_el is not None:
        v = _attr(title_el, "AXValue")
        if isinstance(v, str):
            return v.strip()
    return ""


def _walk(root, limit: int = MAX_NODES):
    """Depth-first, in reading order."""
    stack = [root]
    seen = 0
    while stack and seen < limit:
        el = stack.pop()
        seen += 1
        yield el
        kids = _attr(el, "AXChildren") or []
        stack.extend(reversed(list(kids)))


class MacInspector(Inspector):
    available = True

    def __init__(self):
        super().__init__()
        import ApplicationServices  # noqa: F401  (fail early without pyobjc)

    def _window(self, pid: int):
        from ApplicationServices import AXUIElementCreateApplication

        app = AXUIElementCreateApplication(pid)
        return _attr(app, "AXFocusedWindow") or _attr(app, "AXMainWindow")

    def _element(self, el, role: str, rect, eid: int) -> UIElement:
        value = None
        if role in FIELDS or role in ("AXSlider", "AXIncrementor"):
            v = _attr(el, "AXValue")
            value = str(v) if v is not None else None
        checked = None
        if role in ("AXCheckBox", "AXRadioButton"):
            v = _attr(el, "AXValue")
            checked = bool(v) if isinstance(v, (int, bool)) else None
        return UIElement(
            id=eid, role=ROLES.get(role, "element"), name=_name(el, role), rect=rect, value=value,
            focused=bool(_attr(el, "AXFocused")), enabled=_attr(el, "AXEnabled") is not False,
            checked=checked, password=role == "AXSecureTextField", handle=el,
        )

    def snapshot(self, hwnd, query="", include_text=False, bounds=None):
        """`hwnd` is the frontmost app's process id on macOS."""
        t0 = time.perf_counter()
        win = self._window(hwnd)
        if win is None:
            self.last_error = "no focused window (is the Accessibility permission granted?)"
            self.elements = {}
            return []
        q = query.lower().strip()
        out: list[UIElement] = []
        for el in _walk(win):
            role = _attr(el, "AXRole") or ""
            if role not in INTERACTIVE and not ((include_text or q) and role in ("AXStaticText", "AXHeading")):
                continue
            rect = _frame(el)
            if rect is None or rect[2] - rect[0] < 2 or rect[3] - rect[1] < 2:
                continue
            if bounds and (rect[2] <= bounds[0] or rect[0] >= bounds[2] or rect[3] <= bounds[1] or rect[1] >= bounds[3]):
                continue
            e = self._element(el, role, rect, len(out) + 1)
            if q and q not in e.name.lower() and q not in (e.value or "").lower():
                continue
            out.append(e)
        self.elements = {e.id: e for e in out}
        self.last_snapshot_s = time.perf_counter() - t0
        self.last_path = "ax"
        self.last_error = None if out else "no controls found"
        return out

    # -- web pages --

    def _web_area(self, pid: int):
        win = self._window(pid)
        if win is None:
            return None
        for el in _walk(win, 3000):
            if _attr(el, "AXRole") == "AXWebArea":
                return el
        return None

    def page_info(self, hwnd):
        area = self._web_area(hwnd)
        if area is None:
            return "", ""
        url = _attr(area, "AXURL")
        return (_attr(area, "AXTitle") or _attr(area, "AXDescription") or ""), (str(url) if url is not None else "")

    def read_page(self, hwnd, mode="interactive", query="", limit_chars=12000):
        t0 = time.perf_counter()
        area = self._web_area(hwnd)
        if area is None:
            return ""
        title, url = self.page_info(hwnd)
        view = _frame(area) or (0, 0, 10 ** 6, 10 ** 6)
        lines = [f'Page "{_clip(title, 80)}" {url}'.rstrip()]
        used = len(lines[0])
        q = query.lower().strip()
        elements: list[UIElement] = []
        last_box = None
        for el in _walk(area):
            role = _attr(el, "AXRole") or ""
            heading = role == "AXHeading"
            text = role == "AXStaticText"
            if not (role in INTERACTIVE or heading or (mode in ("all", "text") and text)):
                continue
            rect = _frame(el)
            if rect is None or rect[2] - rect[0] < 1 or rect[3] - rect[1] < 1:
                continue
            name = _name(el, role)
            if text and last_box and _inside(rect, last_box):
                continue
            where = "" if rect[3] > view[1] and rect[1] < view[3] else (" (above)" if rect[3] <= view[1] else " (below)")
            if mode == "text":
                if text or heading:
                    line = name
                else:
                    continue
            elif heading:
                level = _attr(el, "AXValue") if isinstance(_attr(el, "AXValue"), int) else 2
                line = f"{'#' * max(1, min(int(level or 2), 6))} {_clip(name, 120)}{where}"
            elif text:
                line = _clip(name, 300)
            else:
                e = self._element(el, role, rect, len(elements) + 1)
                if q and q not in e.name.lower() and q not in (e.value or "").lower():
                    continue
                elements.append(e)
                parts = [f"#{e.id} {e.role}"]
                if e.name:
                    parts.append(f'"{_clip(e.name, 80)}"')
                if e.value is not None and e.value != e.name and not e.password:
                    parts.append(f'value="{_clip(e.value, 60)}"')
                if e.password:
                    parts.append("(password)")
                line = " ".join(parts) + where
                last_box = rect
            if not line:
                continue
            if used + len(line) > limit_chars:
                lines.append("... (page continues)")
                break
            lines.append(line)
            used += len(line) + 1
        if mode != "text":
            self.elements = {e.id: e for e in elements}
        self.last_snapshot_s = time.perf_counter() - t0
        self.last_path = "ax-web"
        return "\n".join(lines)

    # -- acting --

    def current_rect(self, element_id):
        el = self.get(element_id)
        rect = _frame(el.handle)
        if rect is None:
            raise KeyError(f"Element #{element_id} no longer exists. List the controls again.")
        return rect

    def act(self, element_id, action, value=None):
        from ApplicationServices import AXUIElementPerformAction, AXUIElementSetAttributeValue

        el = self.get(element_id)
        h = el.handle
        if action in ("invoke", "toggle", "select", "expand", "collapse"):
            err = AXUIElementPerformAction(h, "AXPress" if action != "expand" else "AXShowMenu")
            if err != 0 and action == "expand":
                err = AXUIElementPerformAction(h, "AXPress")
        elif action == "set_value":
            if el.password:
                raise RuntimeError("Refusing to type into a password field; ask the user to do it.")
            err = AXUIElementSetAttributeValue(h, "AXValue", value or "")
        elif action == "focus":
            err = AXUIElementSetAttributeValue(h, "AXFocused", True)
        elif action == "scroll_into_view":
            err = AXUIElementPerformAction(h, "AXScrollToVisible")
        else:
            raise RuntimeError(f"unsupported element action {action}")
        if err != 0:
            raise RuntimeError(f"{action} on #{element_id} failed (AX error {err})")
        return f'{action} on #{element_id} {el.role} "{_clip(el.name, 40)}" done.'
