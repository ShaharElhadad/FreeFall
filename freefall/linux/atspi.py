"""Apps and web pages on Linux through AT-SPI, the desktop accessibility bus.

The same model as Windows UI Automation and the macOS Accessibility API: a
snapshot lists the controls of the active window with ids, names, values and
screen boxes; `act` presses, fills, focuses or scrolls them; `read_page` reads a
browser page (its "document web") as text.

It talks D-Bus directly (jeepney, pure Python), so nothing needs compiling.
GTK, Qt, Firefox, Chrome/Chromium (with accessibility on) and LibreOffice expose
their controls this way.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Optional

from ..uia import Inspector, UIElement, _clip, _inside

A11Y = "org.a11y.atspi"
ACC = A11Y + ".Accessible"
ROOT = "/org/a11y/atspi/accessible/root"
NULL_PATH = "/org/a11y/atspi/null"

# AT-SPI role names -> FreeFall's role names (shared with Windows and macOS)
ROLES = {
    "push button": "button", "toggle button": "button", "button": "button", "check box": "checkbox",
    "check menu item": "menuitem", "radio button": "radio", "radio menu item": "menuitem", "combo box": "combobox",
    "entry": "edit", "password text": "edit", "text": "edit", "spin button": "spinner", "slider": "slider",
    "link": "link", "menu item": "menuitem", "menu": "menuitem", "page tab": "tabitem", "list item": "listitem",
    "table cell": "dataitem", "tree item": "treeitem", "table row": "listitem", "heading": "header",
    "label": "text", "static": "text", "paragraph": "text", "image": "image", "document web": "document",
    "document frame": "document", "search box": "edit", "editbar": "edit",
}
INTERACTIVE = {"push button", "toggle button", "button", "check box", "check menu item", "radio button",
               "radio menu item", "combo box", "entry", "password text", "spin button", "slider", "link", "text",
               "menu item", "menu", "page tab", "list item", "table cell", "tree item", "search box", "editbar"}
TEXTUAL = {"label", "static", "paragraph", "heading"}
FIELDS = {"entry", "password text", "text", "combo box", "spin button", "search box", "editbar"}
MAX_NODES = 4000

# AtspiStateType bit numbers
S_ACTIVE, S_CHECKED, S_EDITABLE, S_ENABLED, S_FOCUSABLE, S_FOCUSED = 1, 4, 7, 8, 11, 12
S_SELECTED, S_SENSITIVE, S_SHOWING, S_VISIBLE = 23, 24, 25, 30


def _has(states: int, bit: int) -> bool:
    return bool(states >> bit & 1)


def _kind(role: str, states: int) -> str:
    """The role, with a non-editable "text" counted as plain text (Qt and GTK use one role for both)."""
    if role == "text" and not _has(states, S_EDITABLE):
        return "static"
    return role


class Bus:
    """A connection to the accessibility bus, used by one thread at a time."""

    def __init__(self):
        from jeepney import DBusAddress, Properties, new_method_call
        from jeepney.io.blocking import open_dbus_connection

        self._new, self._Addr, self._Props = new_method_call, DBusAddress, Properties
        session = open_dbus_connection("SESSION")
        try:
            a11y = DBusAddress("/org/a11y/bus", bus_name="org.a11y.Bus", interface="org.a11y.Bus")
            # Ask apps to turn their accessibility on (Chrome, Qt and others wait for this)
            try:
                status = DBusAddress("/org/a11y/bus", bus_name="org.a11y.Bus", interface="org.a11y.Status")
                session.send_and_get_reply(Properties(status).set("IsEnabled", "b", True), timeout=2)
            except Exception:
                pass
            address = session.send_and_get_reply(new_method_call(a11y, "GetAddress"), timeout=3).body[0]
        finally:
            session.close()
        self.conn = open_dbus_connection(address)
        self.lock = threading.RLock()

    def call(self, ref, interface: str, method: str, signature: Optional[str] = None, body=(), timeout=2.0):
        name, path = ref
        msg = self._new(self._Addr(path, bus_name=name, interface=interface), method, signature, tuple(body))
        with self.lock:
            reply = self.conn.send_and_get_reply(msg, timeout=timeout)
        if reply.header.message_type.name == "error":
            raise RuntimeError(f"{interface}.{method}: {reply.body[0] if reply.body else 'error'}")
        return reply.body

    def prop(self, ref, interface: str, name: str):
        name_, path = ref
        msg = self._Props(self._Addr(path, bus_name=name_, interface=interface)).get(name)
        with self.lock:
            reply = self.conn.send_and_get_reply(msg, timeout=2.0)
        if reply.header.message_type.name == "error":
            raise RuntimeError(f"{interface}.{name}: {reply.body[0] if reply.body else 'error'}")
        return reply.body[0][1]

    def pid(self, bus_name: str) -> int:
        from jeepney import DBusAddress

        addr = DBusAddress("/org/freedesktop/DBus", bus_name="org.freedesktop.DBus", interface="org.freedesktop.DBus")
        with self.lock:
            return int(self.conn.send_and_get_reply(
                self._new(addr, "GetConnectionUnixProcessID", "s", (bus_name,)), timeout=2).body[0])

    # -- the few calls everything uses --
    def children(self, ref) -> list:
        return [tuple(c) for c in self.call(ref, ACC, "GetChildren")[0] if c[1] != NULL_PATH]

    def role(self, ref) -> str:
        return self.call(ref, ACC, "GetRoleName")[0]

    def name(self, ref) -> str:
        return self.prop(ref, ACC, "Name") or ""

    def states(self, ref) -> int:
        lo, hi = (list(self.call(ref, ACC, "GetState")[0]) + [0, 0])[:2]
        return int(lo) | int(hi) << 32

    def interfaces(self, ref) -> list[str]:
        return list(self.call(ref, ACC, "GetInterfaces")[0])

    def extents(self, ref) -> Optional[tuple[int, int, int, int]]:
        try:
            x, y, w, h = self.call(ref, A11Y + ".Component", "GetExtents", "u", (0,))[0]  # 0: screen coordinates
        except Exception:
            return None
        if w <= 0 or h <= 0:
            return None
        return int(x), int(y), int(x + w), int(y + h)

    def text(self, ref) -> Optional[str]:
        try:
            return self.call(ref, A11Y + ".Text", "GetText", "ii", (0, -1))[0]
        except Exception:
            return None


_BUS: Optional[Bus] = None
_BUS_LOCK = threading.Lock()


def bus() -> Bus:
    global _BUS
    with _BUS_LOCK:
        if _BUS is None:
            _BUS = Bus()
        return _BUS


class LinuxInspector(Inspector):
    available = True

    def __init__(self):
        super().__init__()
        self.bus = bus()

    # -- finding the window --

    def _app_for_pid(self, pid: int):
        for app in self.bus.children((A11Y + ".Registry", ROOT)):
            try:
                if self.bus.pid(app[0]) == pid:
                    return app
            except Exception:
                continue
        return None

    def _window(self, wid: int):
        """The accessible frame of the active window (`wid` is its X window id)."""
        from .system import window_pid, window_title

        pid = window_pid(wid) if wid else 0
        title = window_title(wid) if wid else ""
        apps = [self._app_for_pid(pid)] if pid else []
        if not apps or apps[0] is None:
            apps = self.bus.children((A11Y + ".Registry", ROOT))
        best = None
        for app in apps:
            if app is None:
                continue
            try:
                frames = self.bus.children(app)
            except Exception:
                continue
            for f in frames:
                try:
                    st = self.bus.states(f)
                except Exception:
                    continue
                if _has(st, S_ACTIVE):
                    return f
                if best is None and title and self.bus.name(f) == title:
                    best = f
                if best is None and pid and _has(st, S_SHOWING):
                    best = f
        return best

    def _walk(self, root, limit: int = MAX_NODES):
        """Depth-first in reading order, skipping what is not on screen."""
        stack = [root]
        seen = 0
        while stack and seen < limit:
            ref = stack.pop()
            seen += 1
            try:
                st = self.bus.states(ref)
            except Exception:
                continue
            if ref is not root and not _has(st, S_SHOWING) and not _has(st, S_VISIBLE):
                continue
            yield ref, st
            try:
                kids = self.bus.children(ref)
            except Exception:
                kids = []
            stack.extend(reversed(kids))

    def _element(self, ref, role: str, st: int, rect, eid: int) -> UIElement:
        value = None
        if role in FIELDS or role in ("slider", "spin button"):
            if role in ("slider", "spin button"):
                try:
                    value = str(self.bus.prop(ref, A11Y + ".Value", "CurrentValue"))
                except Exception:
                    value = None
            elif role != "password text":
                value = self.bus.text(ref)
        checked = None
        if role in ("check box", "radio button", "toggle button", "check menu item", "radio menu item"):
            checked = _has(st, S_CHECKED)
        name = self.bus.name(ref)
        if role in TEXTUAL or role == "static":
            shown = self.bus.text(ref) or ""
            if not name:
                name = shown
            elif shown and shown != name:
                value = shown  # a labelled text: its name, and what it says now
        return UIElement(
            id=eid, role=ROLES.get(role, "element"), name=name.strip(), rect=rect, value=value,
            focused=_has(st, S_FOCUSED), enabled=_has(st, S_ENABLED) or _has(st, S_SENSITIVE),
            checked=checked, password=role == "password text", handle=ref,
        )

    def snapshot(self, hwnd, query="", include_text=False, bounds=None):
        t0 = time.perf_counter()
        win = self._window(hwnd)
        if win is None:
            self.last_error = "no accessible window (is the app's accessibility on?)"
            self.elements = {}
            return []
        q = query.lower().strip()
        out: list[UIElement] = []
        for ref, st in self._walk(win):
            try:
                role = _kind(self.bus.role(ref), st)
            except Exception:
                continue
            if role not in INTERACTIVE and not ((include_text or q) and role in TEXTUAL):
                continue
            rect = self.bus.extents(ref)
            if rect is None or rect[2] - rect[0] < 2 or rect[3] - rect[1] < 2:
                continue
            if bounds and (rect[2] <= bounds[0] or rect[0] >= bounds[2] or rect[3] <= bounds[1] or rect[1] >= bounds[3]):
                continue
            e = self._element(ref, role, st, rect, len(out) + 1)
            if q and q not in e.name.lower() and q not in (e.value or "").lower():
                continue
            out.append(e)
        self.elements = {e.id: e for e in out}
        self.last_snapshot_s = time.perf_counter() - t0
        self.last_path = "atspi"
        self.last_error = None if out else "no controls found"
        return out

    # -- web pages --

    def _document(self, hwnd):
        win = self._window(hwnd)
        if win is None:
            return None
        for ref, _st in self._walk(win, 2500):
            try:
                if self.bus.role(ref) in ("document web", "document frame"):
                    return ref
            except Exception:
                continue
        return None

    def page_info(self, hwnd):
        doc = self._document(hwnd)
        if doc is None:
            return "", ""
        url = ""
        for key in ("DocURL", "URI", "URL"):
            try:
                url = self.bus.call(doc, A11Y + ".Document", "GetAttributeValue", "s", (key,))[0]
            except Exception:
                url = ""
            if url:
                break
        return self.bus.name(doc), url

    def read_page(self, hwnd, mode="interactive", query="", limit_chars=12000):
        t0 = time.perf_counter()
        doc = self._document(hwnd)
        if doc is None:
            return ""
        title, url = self.page_info(hwnd)
        view = self.bus.extents(doc) or (0, 0, 10 ** 6, 10 ** 6)
        lines = [f'Page "{_clip(title, 80)}" {url}'.rstrip()]
        used = len(lines[0])
        q = query.lower().strip()
        elements: list[UIElement] = []
        last_box = None
        for ref, st in self._walk(doc, 8000):
            try:
                role = _kind(self.bus.role(ref), st)
            except Exception:
                continue
            heading = role == "heading"
            text = role in ("paragraph", "static", "label")
            if not (role in INTERACTIVE or heading or (mode in ("all", "text") and text)):
                continue
            rect = self.bus.extents(ref)
            if rect is None:
                continue
            if text and last_box and _inside(rect, last_box):
                continue
            where = "" if rect[3] > view[1] and rect[1] < view[3] else (" (above)" if rect[3] <= view[1] else " (below)")
            if mode == "text":
                if not (text or heading):
                    continue
                line = self.bus.text(ref) or self.bus.name(ref)
            elif heading:
                line = f"## {_clip(self.bus.name(ref) or self.bus.text(ref) or '', 120)}{where}"
            elif text:
                line = _clip(self.bus.text(ref) or self.bus.name(ref), 300)
            else:
                e = self._element(ref, role, st, rect, len(elements) + 1)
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
            line = (line or "").strip()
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
        self.last_path = "atspi-web"
        return "\n".join(lines)

    # -- acting --

    def current_rect(self, element_id):
        el = self.get(element_id)
        rect = self.bus.extents(el.handle)
        if rect is None:
            raise KeyError(f"Element #{element_id} no longer exists. List the controls again.")
        return rect

    def _do_action(self, ref, wanted: tuple[str, ...]) -> bool:
        try:
            actions = self.bus.call(ref, A11Y + ".Action", "GetActions")[0]
        except Exception:
            return False
        names = [str(a[0]).lower() for a in actions]
        for w in wanted:
            if w in names:
                return bool(self.bus.call(ref, A11Y + ".Action", "DoAction", "i", (names.index(w),))[0])
        if names:
            return bool(self.bus.call(ref, A11Y + ".Action", "DoAction", "i", (0,))[0])
        return False

    def act(self, element_id, action, value=None):
        el = self.get(element_id)
        ref = el.handle
        ok = False
        if action in ("invoke", "toggle", "select"):
            ok = self._do_action(ref, ("click", "press", "activate", "toggle", "jump", "select"))
        elif action in ("expand", "collapse"):
            ok = self._do_action(ref, ("expand or contract", "expand", "collapse", "open", "press", "click"))
        elif action == "set_value":
            if el.password:
                raise RuntimeError("Refusing to type into a password field; ask the user to do it.")
            try:
                ok = bool(self.bus.call(ref, A11Y + ".EditableText", "SetTextContents", "s", (value or "",))[0])
            except Exception:
                ok = False
            if not ok and el.role in ("slider", "spinner"):
                self.bus.call(ref, "org.freedesktop.DBus.Properties", "Set", "ssv",
                              (A11Y + ".Value", "CurrentValue", ("d", float(value or 0))))
                ok = True
        elif action == "focus":
            ok = bool(self.bus.call(ref, A11Y + ".Component", "GrabFocus")[0])
        elif action == "scroll_into_view":
            try:
                ok = bool(self.bus.call(ref, A11Y + ".Component", "ScrollTo", "u", (4,))[0])  # anywhere
            except Exception:
                ok = False
        else:
            raise RuntimeError(f"unsupported element action {action}")
        if not ok:
            raise RuntimeError(f"{action} on #{element_id} is not supported by this control; click it instead.")
        return f'{action} on #{element_id} {el.role} "{_clip(el.name, 40)}" done.'


def available() -> str:
    """"" when AT-SPI can be reached, otherwise why not."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") and not os.path.exists(f"/run/user/{os.getuid()}/bus"):
        return "no session D-Bus"
    try:
        bus()
        return ""
    except Exception as e:
        return f"the accessibility bus is not running ({type(e).__name__}: {e})"
