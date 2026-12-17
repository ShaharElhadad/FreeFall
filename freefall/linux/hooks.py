"""Esc to stop, and noticing the user's own clicks and keys, on X11 (the RECORD extension).

RECORD sees the input of the whole X server without taking it from anyone, the
way a screen reader listens. XTest input that FreeFall sends shows up here too,
so input within a moment of FreeFall's own is not counted as the user's.
"""

from __future__ import annotations

import threading

from . import x11

ESCAPE_KEYSYM = 0xFF1B


def run_record(hooks) -> None:  # pragma: no cover - exercised by tests/linux on a real X server
    from Xlib import X, display
    from Xlib.ext import record
    from Xlib.protocol import rq

    ctl = display.Display()
    data = display.Display()
    if not ctl.has_extension("RECORD"):
        hooks.error = "The X server has no RECORD extension, so Esc cannot stop FreeFall."
        return
    esc_codes = {c for c, _i in ctl.keysym_to_keycodes(ESCAPE_KEYSYM)}
    ctx = data.record_create_context(0, [record.AllClients], [{
        "core_requests": (0, 0), "core_replies": (0, 0), "ext_requests": (0, 0, 0, 0),
        "ext_replies": (0, 0, 0, 0), "delivered_events": (0, 0), "device_events": (X.KeyPress, X.ButtonPress),
        "errors": (0, 0), "client_started": False, "client_died": False,
    }])
    data.sync()
    hooks._linux_record = (ctl, ctx)

    def callback(reply):
        if reply.category != record.FromServer or reply.client_swapped or not len(reply.data):
            return
        buf = reply.data
        while len(buf):
            ev, buf = rq.EventField(None).parse_binary_value(buf, data.display, None, None)
            try:
                if ev.type == X.KeyPress and hooks.armed:
                    if ev.detail in esc_codes:
                        if not x11.escape_expected():
                            threading.Thread(target=hooks.on_escape, daemon=True).start()
                    elif hooks.takeover_enabled and not x11.recently_injected():
                        threading.Thread(target=hooks.on_user_input, args=("keyboard",), daemon=True).start()
                elif ev.type == X.ButtonPress and ev.detail in (1, 2, 3) and hooks.armed:
                    if hooks.takeover_enabled and not x11.recently_injected():
                        threading.Thread(target=hooks.on_user_input, args=("mouse",), daemon=True).start()
            except Exception:
                pass

    try:
        data.record_enable_context(ctx, callback)  # blocks until disabled
    finally:
        try:
            ctl.record_free_context(ctx)
            ctl.flush()
        except Exception:
            pass


def stop_record(hooks) -> None:
    rec = getattr(hooks, "_linux_record", None)
    if rec:
        ctl, ctx = rec
        try:
            ctl.record_disable_context(ctx)
            ctl.flush()
        except Exception:
            pass
