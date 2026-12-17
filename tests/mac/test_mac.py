"""Runs only on macOS (CI's macOS machine): Quartz input, screenshots, Accessibility."""

import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")


def test_keys_use_cmd_on_macos():
    from freefall.actions import parse_combo

    assert parse_combo("cmd+c") == (["cmd"], "c")
    assert parse_combo("ctrl+tab") == (["ctrl"], "tab")
    assert parse_combo("win+space") == (["cmd"], "space")


def test_driver_and_screenshot():
    from freefall.mac.input import KEYCODES, MacInputDriver
    from freefall.screen import ScreenCapturer
    from freefall.winput import default_driver

    d = default_driver()
    assert isinstance(d, MacInputDriver)
    x, y = d.cursor_pos()
    d.move(200, 200)
    moved = d.cursor_pos()
    print(f"\ncursor {x, y} -> {moved} (needs the Accessibility permission to move)")
    d.move(x, y)
    cap = ScreenCapturer(1)
    frame = cap.frame(1600)
    rect = cap.monitor_rect()
    print(f"screen {rect.width}x{rect.height} points, frame {frame.width}x{frame.height}")
    assert frame.width > 100 and frame.height > 100
    for k in ("enter", "escape", "cmd", "a", "left", "f5"):
        assert k in KEYCODES


def test_accessibility_and_foreground():
    from freefall.mac.ax import trusted
    from freefall.uia import make_inspector
    from freefall.winutil import foreground

    fg = foreground()
    insp = make_inspector()
    print(f"\nforeground: {fg.describe()}; accessibility allowed: {trusted()}; inspector: {type(insp).__name__}")
    assert fg.hwnd > 0 and fg.process
    if trusted():
        els = insp.snapshot(fg.hwnd)
        print(f"{len(els)} controls in {fg.process}")


def test_mcp_server_over_stdio_on_macos():
    import asyncio
    import os
    from pathlib import Path

    from mcp import StdioServerParameters
    from mcp.client import Client

    root = str(Path(__file__).resolve().parents[2])
    params = StdioServerParameters(command=sys.executable, args=["-m", "freefall", "mcp", "--no-ui"],
                                   env=dict(os.environ, PYTHONPATH=root))

    async def go():
        async with Client(params, read_timeout_seconds=60) as c:
            return await c.list_tools(), await c.call_tool("screenshot", {})

    tools, shot = asyncio.run(go())
    assert {"screenshot", "click", "read"} <= {t.name for t in tools.tools}
    assert [b.type for b in shot.content] == ["text", "image"], shot
