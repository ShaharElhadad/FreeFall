"""The active window, switching windows, and keeping FreeFall's windows out of its own screenshots (X11)."""

from __future__ import annotations

import os

from . import x11

_REGISTERED: set[int] = set()  # X window ids of FreeFall's own windows


def _prop(win, name: str, kind=None):
    d = x11.display()
    from Xlib import X

    p = win.get_full_property(d.intern_atom(name), kind if kind is not None else X.AnyPropertyType)
    return p.value if p is not None else None


def active_window() -> int:
    with x11.lock():
        root = x11.display().screen().root
        v = _prop(root, "_NET_ACTIVE_WINDOW")
        return int(v[0]) if v is not None and len(v) else 0


def window_pid(wid: int) -> int:
    with x11.lock():
        v = _prop(x11.display().create_resource_object("window", wid), "_NET_WM_PID")
        return int(v[0]) if v is not None and len(v) else 0


def window_title(wid: int) -> str:
    with x11.lock():
        d = x11.display()
        w = d.create_resource_object("window", wid)
        v = _prop(w, "_NET_WM_NAME", d.intern_atom("UTF8_STRING"))
        if v is None:
            v = _prop(w, "WM_NAME")
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    return str(v or "")


def process_name(pid: int) -> str:
    """The program's name: the executable's file name, lower-case (e.g. "firefox", "chrome")."""
    if not pid:
        return ""
    try:
        return os.path.basename(os.readlink(f"/proc/{pid}/exe")).lower()
    except OSError:
        try:
            with open(f"/proc/{pid}/comm") as f:
                return f.read().strip().lower()
        except OSError:
            return ""


def foreground():
    """ForegroundInfo for the active window: hwnd is its X window id."""
    from ..winutil import ForegroundInfo

    try:
        wid = active_window()
        if not wid:
            return ForegroundInfo(0, "", "")
        return ForegroundInfo(wid, window_title(wid), process_name(window_pid(wid)))
    except Exception:
        return ForegroundInfo(0, "", "")


def activate(wid: int) -> bool:
    """Ask the window manager to bring a window to the front (EWMH)."""
    from Xlib import X
    from Xlib.protocol import event

    try:
        with x11.lock():
            d = x11.display()
            root = d.screen().root
            win = d.create_resource_object("window", wid)
            ev = event.ClientMessage(window=win, client_type=d.intern_atom("_NET_ACTIVE_WINDOW"),
                                     data=(32, [2, X.CurrentTime, 0, 0, 0]))
            root.send_event(ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            win.configure(stack_mode=X.Above)
            d.sync()
        return True
    except Exception:
        return False


def windows() -> list[tuple[int, str, str]]:
    """(window id, title, program) of the top-level windows, front to back."""
    with x11.lock():
        root = x11.display().screen().root
        v = _prop(root, "_NET_CLIENT_LIST_STACKING") or _prop(root, "_NET_CLIENT_LIST")
        ids = [int(w) for w in (v if v is not None else [])]
    out = []
    for wid in reversed(ids):
        try:
            out.append((wid, window_title(wid), process_name(window_pid(wid))))
        except Exception:
            continue
    return out


def register_window(wid: int) -> None:
    if wid:
        _REGISTERED.add(int(wid))


def _compositing() -> bool:
    with x11.lock():
        d = x11.display()
        owner = d.get_selection_owner(d.intern_atom(f"_NET_WM_CM_S{d.get_default_screen()}"))
        return bool(owner) and owner != 0


def cloak(wid: int, on: bool) -> bool:
    """Hide one of FreeFall's own windows for the moment of a screenshot.

    X11 cannot leave a window out of a capture, so it is made fully transparent
    (with a compositor) or unmapped for that moment."""
    if int(wid) not in _REGISTERED:
        return False
    try:
        from Xlib import Xatom

        with x11.lock():
            d = x11.display()
            # Qt's winId is the client window; the frame (if any) is its parent
            win = d.create_resource_object("window", int(wid))
            if _compositing():
                opacity = d.intern_atom("_NET_WM_WINDOW_OPACITY")
                if on:
                    win.change_property(opacity, Xatom.CARDINAL, 32, [0])
                else:
                    win.delete_property(opacity)
            elif on:
                win.unmap()
            else:
                win.map()
            d.sync()
        return True
    except Exception:
        return False


def is_registered(wid: int) -> bool:
    return bool(wid) and int(wid) in _REGISTERED
