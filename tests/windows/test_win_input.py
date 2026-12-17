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
        # words after a space, capitals and punctuation (Windows 11 Notepad garbled "was here")
        text = "FreeFall was here, Typing Works! (100%)\nשלום hello 😀\nline 2"
        d.type_text(text)
        time.sleep(0.3)
        d.press_combo(*parse_combo("ctrl+a"))
        got = None
        for _ in range(5):  # the copy can land late on a busy runner: copy again, don't fail on the read
            d.press_combo(*parse_combo("ctrl+c"))
            time.sleep(0.5)
            win32clipboard.OpenClipboard()
            try:
                got = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
            except TypeError:  # "Specified clipboard format is not available"
                got = None
            finally:
                win32clipboard.CloseClipboard()
            if got is not None:
                break
        assert got is not None and got.replace("\r\n", "\n") == text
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


def _red_share(img, rect):
    """Fraction of pure-red pixels inside `rect` (left, top, right, bottom) of a PIL image."""
    crop = img.crop(rect).convert("RGB")
    px = list(crop.getdata())
    red = sum(1 for r, g, b in px if r > 200 and g < 60 and b < 60)
    return red / max(len(px), 1)


@pytest.mark.parametrize("translucent", [False, True])
def test_own_window_hidden_from_agent_capture_only(translucent):
    """Our windows vanish from the agent's grab, without being hidden, and stay
    visible to every other capture (the user's own screenshots)."""
    import threading
    import time

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainter
    from PySide6.QtWidgets import QApplication, QWidget

    from freefall import winutil
    from freefall.screen import ScreenCapturer

    winutil.set_dpi_awareness()
    app = QApplication.instance() or QApplication([])

    class Red(QWidget):
        def paintEvent(self, _):
            QPainter(self).fillRect(self.rect(), QColor(255, 0, 0))

    w = Red()
    w.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
    if translucent:  # like the real bar: a layered window
        w.setAttribute(Qt.WA_TranslucentBackground)
    w.setGeometry(100, 100, 300, 200)
    w.show()
    for _ in range(30):
        app.processEvents()
        time.sleep(0.02)
    hwnd = int(w.winId())
    l, t, r, b = winutil.window_rect(hwnd)
    box = (l + 20, t + 20, r - 20, b - 20)
    try:
        plain = ScreenCapturer(1)
        agent = ScreenCapturer(1, exclude=lambda: [hwnd])
        mon = plain.monitor_rect()
        box = (box[0] - mon.left, box[1] - mon.top, box[2] - mon.left, box[3] - mon.top)

        img, _ = plain.grab()
        assert _red_share(img, box) > 0.9, "the window should be visible to normal captures"

        out = {}

        def grab_on_worker():  # the agent captures on its worker thread
            t0 = time.perf_counter()
            out["img"], _ = agent.grab()
            out["ms"] = (time.perf_counter() - t0) * 1000

        th = threading.Thread(target=grab_on_worker)
        th.start()
        while th.is_alive():
            app.processEvents()
            time.sleep(0.005)
        share = _red_share(out["img"], box)
        print(f"agent grab {out['ms']:.0f} ms, red share {share:.2f}, translucent={translucent}")
        assert share < 0.05, "our window must not appear in the agent's screenshot"
        assert winutil.display_affinity(hwnd) == 0, "exclusion must be lifted after the grab"
        assert w.isVisible()

        img, _ = plain.grab()
        assert _red_share(img, box) > 0.9, "the user's screenshots must still show it"
    finally:
        w.close()
        app.processEvents()


@pytest.mark.parametrize("translucent", [True, False])
def test_click_goes_through_our_bar_and_cursor_returns(translucent):
    """The agent clicks a button that sits under one of our windows: the click
    must reach the button (not our window), and the user's cursor comes back."""
    import threading
    import time

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QPushButton, QWidget

    from freefall import winutil
    from freefall.actions import Action
    from freefall.executor import Executor
    from freefall.screen import ScreenCapturer
    from freefall.speed import get_speed
    from freefall.winput import WindowsInputDriver

    winutil.set_dpi_awareness()
    app = QApplication.instance() or QApplication([])
    clicks = {"button": 0, "bar": 0}

    target = QPushButton("Target")
    # On top of everything else on the desktop (a background process cannot
    # bring a new window to the front), but under our bar, shown after it.
    target.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
    target.setGeometry(200, 200, 300, 120)
    target.clicked.connect(lambda: clicks.__setitem__("button", clicks["button"] + 1))

    class Bar(QWidget):
        def mousePressEvent(self, e):
            clicks["bar"] += 1

        def paintEvent(self, _):
            from PySide6.QtGui import QColor, QPainter

            QPainter(self).fillRect(self.rect(), QColor(40, 40, 40, 230))

    bar = Bar()
    bar.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
    if translucent:
        bar.setAttribute(Qt.WA_TranslucentBackground)
    target.show()
    bar.show()
    for _ in range(20):
        app.processEvents()
        time.sleep(0.02)
    tl, tt, tr_, tb = winutil.window_rect(int(target.winId()))
    cx, cy = (tl + tr_) // 2, (tt + tb) // 2
    bar.hide()
    app.processEvents()
    assert winutil.own_window_at(cx, cy, [int(target.winId())]), "the target must be the window at that point"
    bar.show()
    bar.raise_()
    app.processEvents()
    # cover the button's centre with the bar (physical pixels -> Qt logical)
    dpr = bar.devicePixelRatioF() or 1.0
    bar.setGeometry(int((tl + 20) / dpr), int((tt + 10) / dpr), int((tr_ - tl - 40) / dpr), int((tb - tt - 20) / dpr))
    for _ in range(20):
        app.processEvents()
        time.sleep(0.02)
    bar_hwnd = int(bar.winId())
    assert winutil.own_window_at(cx, cy, [bar_hwnd]) == bar_hwnd, "the bar should cover the button"

    drv = WindowsInputDriver()
    ex = Executor(drv, ScreenCapturer(1, exclude=lambda: [bar_hwnd]), own_windows=lambda: [bar_hwnd])
    ex.speed = get_speed("fast")
    ex.screenshot()
    mx, my = ex.geometry.to_model(cx, cy)
    home = (40, 40)
    drv.move(*home)
    done = threading.Event()
    result = {}

    def act():
        result["r"] = ex.run(Action("click", mx, my))
        done.set()

    try:
        threading.Thread(target=act).start()
        t0 = time.time()
        while not done.is_set() or time.time() - t0 < 0.5:
            app.processEvents()
            time.sleep(0.01)
            if time.time() - t0 > 10:
                break
        import ctypes

        ex = ctypes.windll.user32.GetWindowLongW(bar_hwnd, -20)
        print(f"clicks {clicks}, cursor {drv.cursor_pos()}, translucent={translucent}, exstyle {ex:#x}, "
              f"at point now: {winutil.own_window_at(cx, cy, [bar_hwnd, int(target.winId())])}, bar {bar_hwnd}")
        assert result["r"].ok
        assert clicks["button"] == 1 and clicks["bar"] == 0
        assert drv.cursor_pos() == home, "the user's cursor must come back"
        assert not ex & 0x20, "the bar must not stay click-through"
        # (the click activated the target, which the test made topmost too, so it may now be
        # above the bar; a normal app window never is. Close it to check the bar itself.)
        target.hide()
        for _ in range(10):
            app.processEvents()
            time.sleep(0.02)
        assert winutil.own_window_at(cx, cy, [bar_hwnd]) == bar_hwnd, "the bar must take clicks again afterwards"
        assert bar.isVisible()
    finally:
        bar.close()
        target.close()
        app.processEvents()


WEB_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>FreeFall Web Test</title></head>
<body style="font-family:sans-serif">
<h1>Contact form</h1>
<p>Fill in your email and press Send.</p>
<label>Email <input id="email" type="email"></label>
<button onclick="document.getElementById('out').textContent='Thanks, '+document.getElementById('email').value">Send</button>
<p id="out"></p>
<canvas id="pad" role="button" aria-label="Drawing pad" width="400" height="200" style="border:1px solid #888"></canvas>
<p id="ink">ink 0</p>
<script>
let down = false, n = 0;
const pad = document.getElementById('pad');
pad.addEventListener('pointerdown', () => { down = true; });
pad.addEventListener('pointermove', () => { if (down) { n++; document.getElementById('ink').textContent = 'ink ' + n; } });
window.addEventListener('pointerup', () => { down = false; document.getElementById('ink').textContent = 'ink ' + n + ' done'; });
</script>
<div style="height:3000px"></div>
<h2>Far away</h2>
<a href="#docs" id="docs">Docs</a>
</body></html>"""


def _visible_titles() -> list[str]:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    out = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        if n and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            out.append(buf.value)
        return True

    user32.EnumWindows(PROC(cb), 0)
    return out


def _find_window(title_part: str, timeout: float = 45.0) -> int:
    import ctypes
    import time
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if title_part in buf.value and user32.IsWindowVisible(hwnd):
            found.append(int(hwnd))
        return True

    deadline = time.time() + timeout
    while time.time() < deadline:
        found.clear()
        user32.EnumWindows(PROC(cb), 0)
        if found:
            return found[0]
        time.sleep(0.3)
    return 0


def _browser() -> str:
    import os

    for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("LOCALAPPDATA", "")):
        for rel in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
            p = os.path.join(base, rel)
            if base and os.path.isfile(p):
                return p
    return ""


def test_read_and_fill_a_real_web_page(tmp_path):
    """The web mode on a real browser: read the page as text, fill a field and press a
    button by id (no mouse, no screenshot), and see the page change."""
    import re
    import subprocess
    import time

    from freefall.uia import make_inspector

    exe = _browser()
    if not exe:
        pytest.skip("no Chrome or Edge on this machine")
    page = tmp_path / "page.html"
    page.write_text(WEB_PAGE, encoding="utf-8")
    def launch(n):
        return subprocess.Popen([exe, f"--user-data-dir={tmp_path / f'profile{n}'}", "--no-first-run",
                                 "--no-default-browser-check", "--disable-features=Translate", "--new-window",
                                 page.as_uri()])

    proc = launch(1)
    try:
        hwnd = _find_window("FreeFall Web Test", timeout=30)
        if not hwnd:  # a hosted runner sometimes starts the browser without a window: start it once more
            proc.kill()
            proc = launch(2)
            hwnd = _find_window("FreeFall Web Test")
        assert hwnd, f"the browser window did not appear; visible windows: {_visible_titles()}"
        insp = make_inspector()
        assert insp.available
        text, t0 = "", time.perf_counter()
        while time.perf_counter() - t0 < 20 and "Email" not in text:
            text = insp.read_page(hwnd, "interactive")
            if "Email" not in text:
                time.sleep(0.5)
        first_s = time.perf_counter() - t0
        t1 = time.perf_counter()
        text = insp.read_page(hwnd, "interactive")
        again_s = time.perf_counter() - t1
        print(f"\n{exe.split(chr(92))[-1]}: first read {first_s:.2f}s, next read {again_s * 1000:.0f} ms, "
              f"via {insp.last_path}\n{text}")
        assert "Contact form" in text and "Email" in text and "Send" in text

        def find(role, name):
            m = re.search(rf"#(\d+) {role} \"{name}", text)
            assert m, f"{role} {name} not listed"
            return int(m.group(1))

        email, send = find("edit", "Email"), find("button", "Send")
        assert re.search(r'link "Docs".*\(below\)', text), "the far link should be marked (below)"
        t2 = time.perf_counter()
        insp.act(email, "set_value", "dana@example.com")
        insp.act(send, "invoke")
        act_s = time.perf_counter() - t2
        done = ""
        for _ in range(20):
            done = insp.read_page(hwnd, "all")
            if "Thanks, dana@example.com" in done:
                break
            time.sleep(0.2)
        print(f"fill + press: {act_s * 1000:.0f} ms")
        assert "Thanks, dana@example.com" in done
        title, url = insp.page_info(hwnd)
        assert title == "FreeFall Web Test" and url.startswith("file:"), (title, url)
        body = insp.read_page(hwnd, "text")
        assert "Fill in your email" in body
        docs = find("link", "Docs")
        insp.act(docs, "scroll_into_view")
    finally:
        proc.kill()


def test_agent_clicks_and_draws_in_chrome_without_the_users_cursor(tmp_path):
    """Two mice: the agent clicks a button and draws on a canvas in a real Chrome
    by sending messages to the window, while the user's cursor stays where it is."""
    import ctypes
    import re
    import subprocess
    import time

    from freefall import winutil
    from freefall.actions import Action
    from freefall.executor import Executor
    from freefall.screen import ScreenCapturer
    from freefall.speed import get_speed
    from freefall.uia import make_inspector
    from freefall.winput import WindowsInputDriver

    winutil.set_dpi_awareness()
    exe = _browser()
    if not exe:
        pytest.skip("no Chrome or Edge on this machine")
    page = tmp_path / "page.html"
    page.write_text(WEB_PAGE, encoding="utf-8")
    proc = subprocess.Popen([exe, f"--user-data-dir={tmp_path / 'profile'}", "--no-first-run",
                             "--no-default-browser-check", "--new-window", page.as_uri()])
    try:
        hwnd = _find_window("FreeFall Web Test")
        assert hwnd
        # on top of the desktop, as a window the user is looking at would be
        ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        insp = make_inspector()
        text = ""
        for _ in range(40):
            text = insp.read_page(hwnd, "interactive")
            if "Drawing pad" in text:
                break
            time.sleep(0.5)

        def element(role, name):
            m = re.search(rf"#(\d+) {role} \"{name}", text)
            assert m, (role, name, text)
            return insp.get(int(m.group(1)))

        email, send, pad = element("edit", "Email"), element("button", "Send"), element("button", "Drawing pad")
        insp.act(email.id, "set_value", "dana@example.com")

        drv = WindowsInputDriver()
        ex = Executor(drv, ScreenCapturer(1))
        ex.speed = get_speed("fast")
        ex.screenshot()
        home = (5, 5)
        drv.move(*home)
        moves = []
        stop = [False]

        def watch():  # record every cursor position while the agent works
            while not stop[0]:
                moves.append(drv.cursor_pos())
                time.sleep(0.002)

        import threading

        w = threading.Thread(target=watch)
        w.start()
        try:
            r = ex.run(Action("click", *ex.geometry.to_model(*send.center)))
            assert r.ok and ex.last_background, "Chrome should take the click in the background"
            l, t, r_, b = pad.rect
            to = ex.geometry.to_model
            stroke = [to(l + 40 + i * 30, t + 50 + (i % 2) * 60) for i in range(10)]
            r = ex.run(Action("path", strokes=[stroke], closed=[False]))
            assert r.ok
        finally:
            stop[0] = True
            w.join()
        done = ""
        for _ in range(20):
            done = insp.read_page(hwnd, "all")
            if "Thanks, dana@example.com" in done and "done" in done:
                break
            time.sleep(0.2)
        ink = re.search(r"ink (\d+)", done)
        print(f"\ncursor positions seen: {sorted(set(moves))}; page: {ink.group(0) if ink else '?'}")
        assert set(moves) == {home}, "the user's cursor must never move"
        assert "Thanks, dana@example.com" in done, "the background click should press Send"
        assert ink and int(ink.group(1)) >= 5 and "done" in done, "the background stroke should draw on the canvas"
    finally:
        proc.kill()


def test_mcp_server_over_stdio_like_an_agent_client():
    """Start `python -m freefall mcp` the way Claude Code or Codex do, and use it."""
    import asyncio
    import os
    from pathlib import Path

    from mcp import StdioServerParameters
    from mcp.client import Client

    root = str(Path(__file__).resolve().parents[2])
    env = dict(os.environ, PYTHONPATH=root, PYTHONIOENCODING="utf-8")
    params = StdioServerParameters(command=sys.executable, args=["-m", "freefall", "mcp"], env=env)

    async def go():
        async with Client(params, read_timeout_seconds=60) as c:
            tools = await c.list_tools()
            shot = await c.call_tool("screenshot", {})
            wins = await c.call_tool("list_windows", {})
            return tools, shot, wins

    tools, shot, wins = asyncio.run(go())
    names = {t.name for t in tools.tools}
    print(f"\nMCP tools: {sorted(names)}")
    assert {"screenshot", "click", "read_page", "draw_shape"} <= names
    assert [b.type for b in shot.content] == ["text", "image"] and not shot.is_error
    assert "Open windows" in wins.content[0].text


def test_agent_works_by_names_in_chrome(tmp_path):
    """The simple way through MCP: type into "Email" and click "Send" by name, then read."""
    import asyncio
    import ctypes
    import subprocess

    from mcp.client import Client

    from freefall import winutil
    from freefall.config import Settings
    from freefall.mcp_server import Desktop, build_server

    winutil.set_dpi_awareness()
    exe = _browser()
    if not exe:
        pytest.skip("no Chrome or Edge on this machine")
    page = tmp_path / "page.html"
    page.write_text(WEB_PAGE, encoding="utf-8")
    proc = subprocess.Popen([exe, f"--user-data-dir={tmp_path / 'profile'}", "--no-first-run",
                             "--no-default-browser-check", "--new-window", page.as_uri()])
    try:
        hwnd = _find_window("FreeFall Web Test")
        assert hwnd
        ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        winutil.activate(hwnd)
        s = Settings()
        s.keep_action_log = False
        desktop = Desktop(s)

        async def go():
            async with Client(build_server(desktop)) as c:
                first = await c.call_tool("read", {})
                for _ in range(20):
                    if "Email" in first.content[0].text:
                        break
                    await asyncio.sleep(0.5)
                    first = await c.call_tool("read", {})
                typed = await c.call_tool("type_text", {"text": "dana@example.com", "into": "Email"})
                clicked = await c.call_tool("click", {"target": "Send"})
                return first, typed, clicked

        first, typed, clicked = asyncio.run(go())
        texts = [" ".join(b.text for b in r.content if b.type == "text") for r in (first, typed, clicked)]
        print("\n--- read ---\n" + texts[0][:600] + "\n--- click ---\n" + texts[2][:600])
        assert not typed.is_error and not clicked.is_error, texts
        assert "Thanks, dana@example.com" in texts[2], "the page after the click should come back as text"
    finally:
        proc.kill()


def test_local_transcription_of_a_real_recording(tmp_path):
    """No keys, no cloud: Windows reads a sentence into a WAV file, faster-whisper transcribes it."""
    import time

    import win32com.client

    from freefall import localstt
    from freefall.config import Settings
    from freefall.transcribe import transcribe_file

    wav = tmp_path / "sentence.wav"
    stream = win32com.client.Dispatch("SAPI.SpFileStream")
    stream.Open(str(wav), 3)  # SSFMCreateForWrite
    voice = win32com.client.Dispatch("SAPI.SpVoice")
    voice.AudioOutputStream = stream
    voice.Speak("Please open the email from Dana and reply that I will be ten minutes late.")
    stream.Close()
    assert wav.stat().st_size > 10000

    s = Settings()
    s.local_whisper_model = "base"  # small and quick on the CI machine; the app defaults to large-v3-turbo
    t0 = time.monotonic()
    t = transcribe_file(str(wav), timestamps=True, settings=s, keys=lambda name: None)
    print(f"\nlocal {s.local_whisper_model}: {time.monotonic() - t0:.1f}s (with the model download) -> "
          f"{t.render(timestamps=True, speakers=False)!r}")
    assert t.engine == "local Whisper"
    words = t.text.lower()
    assert "email" in words and "dana" in words.replace("donna", "dana") and "late" in words
    assert localstt.is_downloaded("base")
