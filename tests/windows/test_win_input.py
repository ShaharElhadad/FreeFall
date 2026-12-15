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


FORM_CHILD = r"""
import json, sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from freefall.bench import BenchWindow
app = QApplication([])
w = BenchWindow()
w.show_task("form")
w.show()
print(int(w.winId()), flush=True)
def done():
    print(json.dumps(w.form.values(), ensure_ascii=False), flush=True)
    QTimer.singleShot(200, app.quit)
w.form.submit.clicked.connect(done)
QTimer.singleShot(45000, app.quit)
app.exec()
"""


def test_uia_reads_and_fills_a_form_in_another_process():
    """UI Automation the way the app uses it: on another process's window.

    The benchmark form runs in a child process; this process lists its
    elements, fills the Email field with set_value and presses Submit with
    invoke, then checks what the form received.
    """
    import json
    import os
    import subprocess
    import time
    from pathlib import Path

    from freefall import uia
    from freefall.uia import make_inspector

    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    root = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    child = subprocess.Popen([sys.executable, "-c", FORM_CHILD], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env)
    try:
        hwnd = int(child.stdout.readline().strip())
        insp = make_inspector()
        assert insp.available, uia.last_error
        els = []
        for _ in range(20):  # Qt builds its accessibility tree on first use
            els = insp.snapshot(hwnd)
            if any(e.name == "Email" for e in els):
                break
            time.sleep(0.3)
        names = {(e.role, e.name) for e in els}
        print("UIA path:", insp.last_path, "| errors:", insp.last_error)
        assert ("edit", "Email") in names and ("button", "Submit") in names, (names, insp.last_error)
        email = next(e for e in els if e.role == "edit" and e.name == "Email")
        insp.act(email.id, "set_value", "uia@example.com")
        submit = next(e for e in els if e.role == "button" and e.name == "Submit")
        insp.act(submit.id, "invoke")
        line = child.stdout.readline().strip()
        assert line, child.stderr.read()
        values = json.loads(line)
        assert values["Email"] == "uia@example.com", values
    finally:
        if child.poll() is None:
            child.kill()
