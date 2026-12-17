"""The active app, switching apps, and keeping FreeFall's windows out of its own screenshots."""

from __future__ import annotations

import os


def foreground():
    """ForegroundInfo for the frontmost app: hwnd is its process id on macOS."""
    from AppKit import NSWorkspace

    from ..winutil import ForegroundInfo

    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return ForegroundInfo(0, "", "")
    pid = int(app.processIdentifier())
    exe = app.executableURL()
    process = os.path.basename(str(exe.path())) if exe is not None else (app.localizedName() or "")
    title = app.localizedName() or ""
    try:
        from .ax import _attr

        from ApplicationServices import AXUIElementCreateApplication

        win = _attr(AXUIElementCreateApplication(pid), "AXFocusedWindow")
        t = _attr(win, "AXTitle") if win is not None else None
        if isinstance(t, str) and t:
            title = t
    except Exception:
        pass
    return ForegroundInfo(pid, title, process.lower())


def activate(pid: int) -> bool:
    from AppKit import NSApplicationActivateIgnoringOtherApps, NSRunningApplication

    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    return bool(app and app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps))


_REGISTERED: set[int] = set()  # NSView ids of FreeFall's own windows


def register_window(view_id: int) -> None:
    """Only windows FreeFall registered are ever touched (an id is a raw pointer on macOS)."""
    if view_id:
        _REGISTERED.add(int(view_id))


def _nswindow(view_id: int):
    import objc

    view = objc.objc_object(c_void_p=view_id)
    return view.window()


def exclude_from_capture(view_id: int, on: bool = True) -> bool:
    """A Qt window's winId on macOS is its NSView; NSWindowSharingNone keeps the
    window out of screen captures (toggled only for the moment of a grab)."""
    if int(view_id) not in _REGISTERED:
        return False
    try:
        win = _nswindow(view_id)
        if win is None:
            return False
        win.setSharingType_(0 if on else 1)  # NSWindowSharingNone / NSWindowSharingReadOnly
        return True
    except Exception:
        return False


def screen_recording_allowed(prompt: bool = False) -> bool:
    try:
        import Quartz

        if Quartz.CGPreflightScreenCaptureAccess():
            return True
        if prompt:
            Quartz.CGRequestScreenCaptureAccess()
        return False
    except Exception:
        return True  # older macOS: no separate permission
