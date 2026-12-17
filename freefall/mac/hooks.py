"""Esc to stop, and noticing the user's own clicks, on macOS (a listen-only event tap)."""

from __future__ import annotations

import threading

from ..winput import INJECTED_TAG

KEY_ESCAPE = 53


def run_tap(hooks) -> None:  # pragma: no cover - needs a Mac with Input Monitoring allowed
    import Quartz

    def callback(proxy, kind, event, refcon):
        try:
            if Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUserData) == INJECTED_TAG:
                return event
            if kind == Quartz.kCGEventKeyDown and hooks.armed:
                code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
                if code == KEY_ESCAPE:
                    threading.Thread(target=hooks.on_escape, daemon=True).start()
                elif hooks.takeover_enabled:
                    threading.Thread(target=hooks.on_user_input, args=("keyboard",), daemon=True).start()
            elif kind in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown):
                if hooks.armed and hooks.takeover_enabled:
                    threading.Thread(target=hooks.on_user_input, args=("mouse",), daemon=True).start()
        except Exception:
            pass
        return event

    mask = (Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown) | Quartz.CGEventMaskBit(Quartz.kCGEventLeftMouseDown)
            | Quartz.CGEventMaskBit(Quartz.kCGEventRightMouseDown))
    tap = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                                  Quartz.kCGEventTapOptionListenOnly, mask, callback, None)
    if tap is None:
        hooks.error = "FreeFall needs the Input Monitoring permission for Esc to stop it (System Settings, Privacy & Security)."
        return
    source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
    loop = Quartz.CFRunLoopGetCurrent()
    Quartz.CFRunLoopAddSource(loop, source, Quartz.kCFRunLoopCommonModes)
    Quartz.CGEventTapEnable(tap, True)
    hooks._mac_loop = loop
    Quartz.CFRunLoopRun()
