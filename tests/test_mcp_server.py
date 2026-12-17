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


# ------------------------------------------------- the simple way: by name


from freefall.uia import Inspector, UIElement  # noqa: E402


class FakeApp(Inspector):
    available = True

    def __init__(self, browser=False):
        super().__init__()
        self.browser = browser
        self.acted = []
        self.elements = {}

    def _fill(self):
        self.elements = {
            1: UIElement(1, "edit", "Email", (100, 100, 400, 130)),
            2: UIElement(2, "button", "Send message", (100, 200, 200, 240)),
            3: UIElement(3, "button", "Send", (300, 200, 400, 240)),
            4: UIElement(4, "edit", "Password", (100, 300, 400, 330), password=True),
        }

    def snapshot(self, hwnd, query="", include_text=False, bounds=None):
        self._fill()
        return list(self.elements.values())

    def read_page(self, hwnd, mode="interactive", query="", limit_chars=12000):
        self._fill()
        return 'Page "Contact" https://x.example\n#1 edit "Email"\n#3 button "Send"'

    def current_rect(self, element_id):
        return self.elements[element_id].rect

    def act(self, element_id, action, value=None):
        self.acted.append((element_id, action))
        return "ok"


def app_desktop(executor, browser=False):
    executor._inspector = FakeApp(browser)
    d = make(executor)
    proc = "chrome.exe" if browser else "app.exe"
    executor.foreground = lambda: ForegroundInfo(1, "Contact", proc)
    return d


def test_rank_prefers_the_exact_name():
    from freefall.mcp_server import rank

    els = [UIElement(1, "button", "Send message", (0, 0, 1, 1)), UIElement(2, "button", "Send", (0, 0, 1, 1)),
           UIElement(3, "link", "Resend", (0, 0, 1, 1))]
    assert [e.id for e in rank(els, "send")] == [2, 1, 3]
    assert rank(els, "cancel") == []


def test_click_and_type_by_name(executor):
    d = app_desktop(executor)
    results, _ = run(d, [
        ("click", {"target": "send"}),
        ("type_text", {"text": "dana@example.com", "into": "email"}),
    ])
    clicked, typed = results
    assert not clicked.is_error and 'button "Send"' in text(clicked)
    assert not typed.is_error and 'edit "Email"' in text(typed)
    ev = executor.driver.events
    assert ("type", "dana@example.com") in ev and ("key", "a", True) in ev


def test_unknown_name_lists_what_is_there(executor):
    results, _ = run(app_desktop(executor), [("click", {"target": "Checkout"})])
    assert results[0].is_error and "'Send'" in text(results[0])


def test_refuses_to_type_a_password(executor):
    results, _ = run(app_desktop(executor), [("type_text", {"text": "x", "into": "Password"})])
    assert results[0].is_error and "password" in text(results[0]).lower()


def test_read_and_auto_observe_in_a_browser(executor):
    d = app_desktop(executor, browser=True)
    results, _ = run(d, [("read", {}), ("click", {"target": "Send"})])
    page, clicked = results
    assert "Contact" in text(page) and '#3 button "Send"' in text(page)
    assert 'Page "Contact"' in text(clicked)  # the page came back after the click, no extra call


# ---------------------------------------------------------------- setup


def test_setup_connects_installed_agents_and_keeps_their_settings(tmp_path, monkeypatch):
    import json as _json

    from freefall import mcp_setup

    home, appdata = tmp_path / "home", tmp_path / "appdata"
    (home / ".cursor").mkdir(parents=True)
    (home / ".cursor" / "mcp.json").write_text(_json.dumps({"mcpServers": {"other": {"command": "x"}}}))
    (appdata / "Code" / "User").mkdir(parents=True)
    (home / ".codex").mkdir()
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr(mcp_setup.shutil, "which", lambda name: None)
    cmd = ["C:/FreeFall/freefall-mcp.exe"]
    results = {r.client: r.status for r in mcp_setup.setup(cmd)}
    assert results["Cursor"] == "added" and results["VS Code"] == "added" and results["Codex"] == "added"
    assert results["Claude Desktop"] == "missing" and results["Claude Code"] == "missing"
    cursor = _json.loads((home / ".cursor" / "mcp.json").read_text())
    assert cursor["mcpServers"]["other"] == {"command": "x"}  # kept
    assert cursor["mcpServers"]["freefall"] == {"command": cmd[0], "args": []}
    assert (home / ".cursor" / "mcp.json.bak").exists()
    vscode = _json.loads((appdata / "Code" / "User" / "mcp.json").read_text())
    assert vscode["servers"]["freefall"]["type"] == "stdio"
    assert '[mcp_servers.freefall]' in (home / ".codex" / "config.toml").read_text()
    again = {r.client: r.status for r in mcp_setup.setup(cmd)}
    assert again["Cursor"] == again["VS Code"] == again["Codex"] == "already"
    assert "Cursor: connected" in mcp_setup.report(mcp_setup.setup(cmd)).replace("already connected", "connected")


def test_setup_with_claude_code_cli(monkeypatch):
    from freefall import mcp_setup

    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        return type("R", (), {"returncode": 1 if args[1:3] == ["mcp", "get"] else 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(mcp_setup.shutil, "which", lambda name: "/bin/claude" if name == "claude" else None)
    r = mcp_setup.claude_code(["freefall-mcp"], run=fake_run)
    assert r.status == "added"
    assert calls[-1] == ["/bin/claude", "mcp", "add", "--scope", "user", "freefall", "--", "freefall-mcp"]


def _two_windows(monkeypatch):
    import freefall.mcp_server as ms

    monkeypatch.setattr(ms, "_windows", lambda: [(1, "Notepad", "notepad.exe"), (7, "Chat — Claude", "claude.exe")])
    return ms


def test_keys_are_not_typed_into_a_window_that_changed_under_the_agent(executor, monkeypatch):
    _two_windows(monkeypatch)
    d = make(executor)
    first, _ = run(d, [("screenshot", {})])  # the agent saw Notepad
    executor.foreground = lambda: ForegroundInfo(7, "Chat — Claude", "claude.exe")  # the user's chat came up
    before = len(executor.driver.events)
    results, _ = run(d, [("press", {"keys": "enter"})])
    assert results[0].is_error and "Nothing was typed" in text(results[0]) and "Notepad" in text(results[0])
    assert len(executor.driver.events) == before  # no key reached the chat
    results, _ = run(d, [("press", {"keys": "enter"})])
    assert not results[0].is_error and "claude.exe" in text(results[0])  # repeated: typed where asked


def test_keys_go_back_to_the_app_when_the_bar_has_the_focus(executor, monkeypatch):
    ms = _two_windows(monkeypatch)
    d = make(executor)
    run(d, [("screenshot", {})])
    executor.foreground = lambda: ForegroundInfo(9, "FreeFall", "freefall.exe")
    activated = []

    def activate(hwnd):
        activated.append(hwnd)
        executor.foreground = lambda: ForegroundInfo(1, "Notepad", "notepad.exe")
    monkeypatch.setattr(ms.winutil, "activate", activate)
    results, _ = run(d, [("paste", {"text": "hello"})])
    assert not results[0].is_error and activated == [1] and "Notepad" in text(results[0])


def test_browser_shortcuts_outside_a_browser_point_to_navigate(executor):
    results, _ = run(make(executor), [("press", {"keys": "ctrl+l"})])
    assert results[0].is_error and "navigate" in text(results[0])


def test_wait_for_user_returns_when_the_user_is_done(executor, monkeypatch):
    import freefall.mcp_server as ms

    d = make(executor)
    screens = iter(["Sign in to continue", "Sign in to continue", "Inbox  Compose"])
    monkeypatch.setattr(d, "_screen_text", lambda: next(screens))
    monkeypatch.setattr(ms.time, "sleep", lambda s: None)
    results, tools = run(d, [("wait_for_user", {"message": "Sign in to Gmail", "until_text": "Compose"})])
    assert "wait_for_user" in {t.name for t in tools.tools}
    assert not results[0].is_error and "The user is done" in text(results[0])
