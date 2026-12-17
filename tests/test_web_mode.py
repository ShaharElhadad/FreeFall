"""Web mode: read_page / navigate tools, and text-first results in browsers."""

import pytest

from freefall.actions import Action
from freefall.agent.base import StepResult, ToolCall, custom_tool_to_action
from freefall.uia import Inspector, UIElement, is_browser
from freefall.winutil import ForegroundInfo
from tests.test_session import make


class FakePage(Inspector):
    available = True

    def __init__(self):
        super().__init__()
        self.reads = 0
        self.elements = {1: UIElement(1, "button", "Pay", (100, 100, 200, 140))}

    def read_page(self, hwnd, mode="interactive", query="", limit_chars=12000):
        self.reads += 1
        return 'Page "Shop" https://shop.example\n# Cart\n#1 button "Pay"'

    def page_info(self, hwnd):
        return "Shop", "https://shop.example"

    def snapshot(self, hwnd, query="", include_text=False, bounds=None):
        return []

    def act(self, element_id, action, value=None):
        return f"{action} on #{element_id} done."


def test_tools_validate():
    a = custom_tool_to_action("read_page", {"mode": "text", "query": "price"})
    assert (a.kind, a.detail, a.text) == ("read_page", "text", "price")
    assert custom_tool_to_action("navigate", {"url": " https://x.y "}).text == "https://x.y"
    with pytest.raises(ValueError):
        custom_tool_to_action("read_page", {"mode": "pdf"})
    with pytest.raises(ValueError):
        custom_tool_to_action("navigate", {"url": "a\nb"})
    assert is_browser("Chrome.exe") and is_browser("msedge.exe") and not is_browser("notepad.exe")


def browser_session(executor, steps):
    executor._inspector = FakePage()
    executor.foreground = lambda: ForegroundInfo(5, "Shop - Google Chrome", "chrome.exe")
    s, be, ev = make(executor, steps)
    s.foreground = executor.foreground
    return s, be, ev


def test_element_steps_in_a_browser_come_back_as_text(executor):
    step = StepResult([ToolCall("a", "action", [Action("element", element_id=1, element_action="invoke")])], "")
    s, be, ev = browser_session(executor, [step, StepResult([], "Paid")])
    s.submit("pay")
    s.wait(5)
    results = [e for e in be.log if e[0] == "results"][0][1]
    call_id, ok, text, has_frame = results[0]
    assert ok and not has_frame and 'button "Pay"' in text and "as text" in text


def test_clicks_at_coordinates_still_get_a_screenshot(executor):
    step = StepResult([ToolCall("a", "computer", [Action("click", 10, 10)])], "")
    s, be, ev = browser_session(executor, [step, StepResult([], "ok")])
    s.submit("click it")
    s.wait(5)
    results = [e for e in be.log if e[0] == "results"][0][1]
    assert results[0][3]  # has a frame


def test_text_first_can_be_turned_off(executor):
    step = StepResult([ToolCall("a", "action", [Action("element", element_id=1, element_action="invoke")])], "")
    s, be, ev = browser_session(executor, [step, StepResult([], "ok")])
    s.browser_text_first = False
    s.submit("pay")
    s.wait(5)
    assert [e for e in be.log if e[0] == "results"][0][1][0][3]


def test_read_page_and_navigate_actions(executor):
    executor._inspector = FakePage()
    executor.foreground = lambda: ForegroundInfo(5, "Shop", "msedge.exe")
    executor.screenshot()
    r = executor.run(Action("read_page", detail="interactive"))
    assert r.ok and "#1 button" in r.text and "element_action" in r.text
    r = executor.run(Action("navigate", text="https://shop.example"))
    assert r.ok and "Shop" in r.text
    ev = executor.driver.events
    assert ("key", "l", True) in ev and ("key", "enter", True) in ev
    executor.foreground = lambda: ForegroundInfo(6, "Notes", "notepad.exe")
    assert not executor.run(Action("navigate", text="https://x")).ok
