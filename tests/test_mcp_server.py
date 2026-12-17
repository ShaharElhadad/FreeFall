"""The MCP server, through a real MCP client connected in-process."""

import asyncio

import pytest

pytest.importorskip("mcp")

from mcp.client import Client  # noqa: E402

from freefall.config import Settings  # noqa: E402
from freefall.mcp_server import Desktop, build_server  # noqa: E402
from freefall.winutil import ForegroundInfo  # noqa: E402


def make(executor):
    executor.foreground = lambda: ForegroundInfo(1, "Notepad", "notepad.exe")
    s = Settings()
    s.keep_action_log = False
    return Desktop(s, executor=executor)


def run(desktop, calls):
    async def go():
        async with Client(build_server(desktop)) as c:
            out = []
            for name, args in calls:
                out.append(await c.call_tool(name, args))
            return out, await c.list_tools()
    return asyncio.run(go())


def text(result):
    return " ".join(b.text for b in result.content if b.type == "text")


def test_tools_are_listed_with_descriptions(executor):
    _, tools = run(make(executor), [])
    names = {t.name for t in tools.tools}
    assert {"screenshot", "click", "type_text", "press", "paste", "read_page", "navigate", "ui_elements",
            "element_action", "draw_shape", "trace_shape", "list_windows", "focus_window", "open"} <= names
    assert all(t.description for t in tools.tools)


def test_screenshot_then_click_and_type(executor):
    results, _ = run(make(executor), [
        ("screenshot", {}),
        ("click", {"x": 100, "y": 50}),
        ("type_text", {"text": "שלום", "observe": "screenshot"}),
        ("press", {"keys": "ctrl+s"}),
    ])
    shot, click, typed, pressed = results
    assert [b.type for b in shot.content] == ["text", "image"] and "Notepad" in text(shot)
    assert not click.is_error and "Click" in text(click)
    assert [b.type for b in typed.content] == ["text", "text", "image"]
    ev = executor.driver.events
    assert ("button", "left", True) in ev and ("type", "שלום") in ev and ("key", "s", True) in ev
    assert not pressed.is_error


def test_errors_reach_the_agent_as_tool_errors(executor):
    results, _ = run(make(executor), [
        ("press", {"keys": "hyperspace"}),
        ("element_action", {"element": 9, "action": "invoke"}),
        ("drag", {"points": [[1, 1]]}),
    ])
    assert all(r.is_error for r in results)
    assert "Key names" in text(results[0])


def test_blocked_app_is_refused(executor):
    d = make(executor)
    executor.foreground = lambda: ForegroundInfo(5, "Vault", "keepass.exe")
    results, _ = run(d, [("click", {"x": 10, "y": 10})])
    assert results[0].is_error and "keepass" in text(results[0]).lower()


def test_esc_stops_the_agent_until_it_asks(executor):
    d = make(executor)
    d.user_stop()
    results, _ = run(d, [("screenshot", {})])
    assert results[0].is_error and "Esc" in text(results[0])
    d._stopped_at -= 60  # after the cool-off the agent may continue
    results, _ = run(d, [("screenshot", {})])
    assert not results[0].is_error


def test_draw_shape_from_svg(executor):
    results, _ = run(make(executor), [("draw_shape", {"box": [10, 10, 200, 200], "observe": "none",
                                                      "svg": "<svg viewBox='0 0 10 10'><circle cx='5' cy='5' r='4'/></svg>"})])
    assert not results[0].is_error and "Drew shape" in text(results[0])
    assert executor.driver.events.count(("button", "left", True)) == 1
