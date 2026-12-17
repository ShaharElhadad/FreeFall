"""Linux end to end on a real X server: input, the active window, AT-SPI, screenshots and Esc.

Needs an X11 session with a window manager, a session D-Bus and the AT-SPI bus
(CI starts Xvfb, openbox and at-spi-bus-launcher). Skipped elsewhere.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

if not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"):
    pytest.skip("needs Linux with an X server", allow_module_level=True)

HERE = Path(__file__).parent


@pytest.fixture(scope="module")
def target():
    env = dict(os.environ, QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1", QT_ACCESSIBILITY="1")
    env.pop("QT_QPA_PLATFORM", None)  # a real X11 window
    p = subprocess.Popen([sys.executable, str(HERE / "target_app.py")], env=env, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "ready"
    time.sleep(1.5)
    yield p
    p.terminate()
    p.wait(5)


def _wait(fn, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return fn()


def test_session_is_usable():
    from freefall.linux.x11 import session_problem

    assert session_problem() == ""


def test_foreground_is_the_test_window(target):
    from freefall import winutil

    fg = _wait(lambda: winutil.foreground() if winutil.foreground().title == "FreeFall Linux test" else None)
    assert fg and fg.hwnd and fg.title == "FreeFall Linux test"
    assert fg.process.startswith("python")


def test_reads_the_controls_and_acts_on_them(target):
    from freefall import uia, winutil
    from freefall.winput import default_driver

    insp = uia.make_inspector()
    assert insp.available, uia.last_error
    fg = winutil.foreground()
    els = _wait(lambda: insp.snapshot(fg.hwnd))
    roles = {(e.role, e.name) for e in els}
    print(sorted(roles), f"{insp.last_snapshot_s * 1000:.0f} ms")
    assert ("button", "Send") in roles and ("checkbox", "Remember me") in roles
    field = next(e for e in els if e.role == "edit")

    # fill the field through accessibility, press the button with the mouse
    insp.act(field.id, "set_value", "hello")
    send = next(e for e in els if e.name == "Send")
    drv = default_driver()
    assert type(drv).__name__ == "LinuxInputDriver"
    drv.move(*send.center)
    drv.click()
    status = lambda: next((e for e in insp.snapshot(fg.hwnd, include_text=True)  # noqa: E731
                           if e.name.startswith("sent")), None)
    got = _wait(status)
    assert got and got.name == "sent: hello"


def test_types_any_language(target):
    from freefall import uia, winutil
    from freefall.winput import default_driver

    insp = uia.make_inspector()
    fg = winutil.foreground()
    field = next(e for e in insp.snapshot(fg.hwnd) if e.role == "edit")
    drv = default_driver()
    drv.move(*field.center)
    drv.click()
    drv.key("ctrl", True); drv.key("a", True); drv.key("a", False); drv.key("ctrl", False)
    drv.type_text("Hi שלום – ok!")
    value = _wait(lambda: next(e for e in insp.snapshot(fg.hwnd) if e.role == "edit").value == "Hi שלום – ok!")
    assert value, next(e for e in insp.snapshot(fg.hwnd) if e.role == "edit").value


def test_screenshot_and_cursor(target):
    from freefall.winput import default_driver
    from freefall.screen import ScreenCapturer

    drv = default_driver()
    drv.move(300, 200)
    assert drv.cursor_pos() == (300, 200)
    img, rect = ScreenCapturer(1).grab()
    assert img.width > 100 and img.height > 100 and rect.width == img.width
    assert img.convert("L").getextrema() != (0, 0)  # not a black frame


def test_physical_escape_stops_but_freefalls_own_does_not(target):
    from freefall.winhooks import Hooks
    from freefall.winput import default_driver

    stops = []
    hooks = Hooks("", on_hotkey=lambda: None, on_escape=lambda: stops.append(1), on_user_input=lambda k: None)
    hooks.start()
    time.sleep(0.5)
    hooks.arm(True)
    try:
        default_driver().key("escape", True)
        default_driver().key("escape", False)
        time.sleep(0.6)
        assert stops == []  # FreeFall's own Esc (e.g. closing a menu) does not stop it
        time.sleep(0.4)
        subprocess.run(["xdotool", "key", "Escape"], check=True)  # the user's
        assert _wait(lambda: stops, 3)
    finally:
        hooks.stop()


def test_list_and_focus_windows(target):
    from freefall.mcp_server import _windows

    rows = _windows()
    assert any(t == "FreeFall Linux test" for _w, t, _p in rows)


def test_an_agent_uses_it_over_mcp(target):
    """What Claude Code or Codex does: type into a field by name, click a button by name, read the window."""
    import asyncio

    from mcp import StdioServerParameters
    from mcp.client import Client

    from freefall import winutil

    root = str(HERE.parents[1])
    fg = winutil.foreground()
    winutil.activate(fg.hwnd)
    params = StdioServerParameters(command=sys.executable, args=["-m", "freefall", "mcp", "--no-ui"],
                                   env=dict(os.environ, PYTHONPATH=root))

    async def go():
        async with Client(params, read_timeout_seconds=60) as c:
            tools = await c.list_tools()
            shot = await c.call_tool("screenshot", {})
            typed = await c.call_tool("type_text", {"text": "from the agent", "into": "Message", "observe": "none"})
            clicked = await c.call_tool("click", {"target": "Send", "observe": "none"})
            await asyncio.sleep(0.5)
            read = await c.call_tool("read", {})
            return tools, shot, typed, clicked, read

    tools, shot, typed, clicked, read = asyncio.run(go())
    assert {"screenshot", "click", "read", "type_text"} <= {t.name for t in tools.tools}
    assert [b.type for b in shot.content] == ["text", "image"], shot
    assert not typed.is_error and not clicked.is_error, (typed, clicked)
    text = "\n".join(b.text for b in read.content if b.type == "text")
    print(text)
    assert "sent: from the agent" in text
