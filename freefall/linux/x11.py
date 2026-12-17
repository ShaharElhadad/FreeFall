"""One shared X11 connection (python-xlib), and what kind of session this is."""

from __future__ import annotations

import os
import threading
import time

_LOCK = threading.RLock()
_DISPLAY = None
_last_injected = 0.0  # when FreeFall last sent input, to tell it from the user's
_expected_escape_until = 0.0


def session_problem() -> str:
    """Why FreeFall cannot see or control this desktop, or "" when it can."""
    if not os.environ.get("DISPLAY"):
        if os.environ.get("WAYLAND_DISPLAY"):
            return ("FreeFall needs an X11 session on Linux for now: at the login screen choose "
                    "\"GNOME on Xorg\" (or your desktop's X11 session).")
        return "No graphical session found (DISPLAY is not set)."
    if os.environ.get("XDG_SESSION_TYPE") == "wayland" or os.environ.get("WAYLAND_DISPLAY"):
        return ("This is a Wayland session: FreeFall can only see and control X11 (XWayland) apps here. "
                "For the whole desktop choose \"GNOME on Xorg\" (or your desktop's X11 session) at login.")
    return ""


def display():
    """The shared connection. Use it inside `with lock():`."""
    global _DISPLAY
    with _LOCK:
        if _DISPLAY is None:
            from Xlib import display as xdisplay

            _DISPLAY = xdisplay.Display()
        return _DISPLAY


def lock():
    return _LOCK


def mark_injected(escape: bool = False) -> None:
    global _last_injected, _expected_escape_until
    _last_injected = time.monotonic()
    if escape:
        _expected_escape_until = max(_expected_escape_until, _last_injected + 0.5)


def recently_injected(window: float = 0.12) -> bool:
    return time.monotonic() - _last_injected < window


def escape_expected() -> bool:
    return time.monotonic() < _expected_escape_until


def atom(name: str) -> int:
    with _LOCK:
        return display().intern_atom(name)
