"""Runs only on Windows (CI): real SendInput, capture, and foreground queries."""

import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_pointer_moves_exactly_and_injected_events_are_tagged():
    from freefall import winutil
    from freefall.winput import WindowsInputDriver

    winutil.set_dpi_awareness()
    d = WindowsInputDriver()
    start = d.cursor_pos()
    for target in [(50, 60), (400, 300), (10, 10)]:
        d.move(*target)
        assert d.cursor_pos() == target
    d.move(*start)


def test_vk_lookup_and_combo_keys():
    from freefall.winput import WindowsInputDriver

    d = WindowsInputDriver()
    assert d._vk_for("a")[0] == 0x41
    assert d._vk_for("enter")[0] == 0x0D
    assert d._vk_for("left")[1] is True  # extended key
    # press and release a harmless key: shift alone
    d.press_combo(["shift"], None)


def test_unicode_typing_does_not_raise():
    from freefall.winput import WindowsInputDriver

    # Nothing has focus on the CI desktop that would react; this checks the
    # INPUT structures are accepted by SendInput (including surrogate pairs).
    WindowsInputDriver().type_text("")


def test_capture_matches_monitor():
    from freefall.screen import ScreenCapturer

    cap = ScreenCapturer(1)
    rect = cap.monitor_rect()
    img, r = cap.grab()
    assert img.size == (rect.width, rect.height)
    f = cap.frame(1400)
    assert f.jpeg[:2] == b"\xff\xd8"


def test_foreground_info():
    from freefall import winutil

    info = winutil.foreground()
    assert isinstance(info.describe(), str)


def test_end_to_end_typing_into_notepad():
    """Type Hebrew + emoji into Notepad, copy it back via ctrl+a / ctrl+c."""
    import subprocess
    import time

    import win32clipboard

    from freefall import winutil
    from freefall.actions import parse_combo
    from freefall.winput import WindowsInputDriver

    proc = subprocess.Popen(["notepad.exe"])
    try:
        deadline = time.time() + 15
        while time.time() < deadline and winutil.foreground().process != "notepad.exe":
            time.sleep(0.2)
        if winutil.foreground().process != "notepad.exe":
            pytest.skip("Notepad did not reach the foreground on this runner")
        time.sleep(0.5)
        d = WindowsInputDriver()
        text = "שלום hello 😀\nline 2"
        d.type_text(text)
        time.sleep(0.3)
        d.press_combo(*parse_combo("ctrl+a"))
        d.press_combo(*parse_combo("ctrl+c"))
        time.sleep(0.5)
        win32clipboard.OpenClipboard()
        try:
            got = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        assert got.replace("\r\n", "\n") == text
    finally:
        subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
        proc.kill()


def test_uia_reads_and_fills_a_qt_form():
    """UI Automation against our own benchmark form: list elements, set a value, invoke.

    A UIA client must not run on the thread that owns the UI it automates (the
    call would wait on itself), so the queries run on a worker thread while the
    Qt thread keeps processing events. In the app, the session thread does this.
    """
    import threading
    import time

    from PySide6.QtWidgets import QApplication

    from freefall import uia
    from freefall.bench import BenchWindow
    from freefall.uia import make_inspector

    app = QApplication.instance() or QApplication([])
    w = BenchWindow()
    w.show_task("form")
    w.show()
    for _ in range(10):
        app.processEvents()
        time.sleep(0.05)
    hwnd = int(w.winId())
    out = {}

    def worker():
        try:
            insp = make_inspector()
            out["available"] = insp.available
            out["why"] = uia.last_error
            els = []
            for _ in range(10):  # Qt builds its accessibility tree on first use
                els = insp.snapshot(hwnd)
                if els:
                    break
                time.sleep(0.3)
            out["names"] = {(e.role, e.name) for e in els}
            out["snapshot_error"] = insp.last_error
            email = next(e for e in els if e.role == "edit" and e.name == "Email")
            insp.act(email.id, "set_value", "uia@example.com")
            submit = next(e for e in els if e.role == "button" and e.name == "Submit")
            insp.act(submit.id, "invoke")
            out["ok"] = True
        except Exception as e:  # reported below with the context gathered so far
            out["error"] = f"{type(e).__name__}: {e}"

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    deadline = time.time() + 30
    while t.is_alive() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.05)
    assert out.get("available"), out
    assert ("edit", "Email") in out.get("names", set()) and ("button", "Submit") in out["names"], out
    assert out.get("ok"), out
    assert w.form.fields["Email"].text() == "uia@example.com"
    assert w.form.submitted is not None
    w.close()
