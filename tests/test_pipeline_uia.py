"""Pipelined execution and the UI Automation path (with a fake inspector)."""

import threading
import time
from types import SimpleNamespace as NS

import pytest

from freefall.actions import Action
from freefall.agent.anthropic_backend import AnthropicBackend
from freefall.agent.base import StepResult, StreamCallbacks, ToolCall, custom_tool_to_action
from freefall.agent.openai_backend import OpenAIBackend
from freefall.speed import get_speed
from freefall.uia import Inspector, UIElement, format_elements
from freefall.winutil import ForegroundInfo

from test_backends import FakeAnthropic, FakeResponses, FakeStream, msg, tool_use
from test_session import Events, Script, make


# ----------------------------------------------------------------- pipelining


def test_anthropic_hands_over_calls_mid_stream():
    b1 = tool_use("t1", "left_click", {"coordinate": [5, 5]})
    b2 = tool_use("t2", "type", {"text": "hi"})
    order = []
    events = [
        NS(type="content_block_stop", content_block=b1),
        NS(type="text", text="x"),  # arrives after t1 already ran
        NS(type="content_block_stop", content_block=b2),
    ]

    class Recording(FakeStream):
        def __iter__(self):
            for e in self.events:
                order.append(("event", e.type))
                yield e

    fake = FakeAnthropic([Recording(events, msg([b1, b2]))])
    be = AnthropicBackend("claude-opus-5-5", "sys", client=fake)
    be.add_user_message("x", None)
    got = []
    cb = StreamCallbacks(on_call=lambda c: (got.append(c.id), order.append(("run", c.id))))
    res = be.step(get_speed("default"), threading.Event(), cb)
    assert got == ["t1", "t2"]
    assert order.index(("run", "t1")) < order.index(("event", "text"))
    assert [c.id for c in res.calls] == ["t1", "t2"]
    assert be._toolset_ids == {"t1", "t2"}


def test_openai_hands_over_calls_mid_stream():
    item = NS(type="computer_call", call_id="c1", action={"type": "click", "x": 1, "y": 1, "button": "left"},
              actions=None, pending_safety_checks=[])
    response = NS(id="r", usage=None, output=[item])
    responses = FakeResponses([[NS(type="response.output_item.done", item=item),
                                NS(type="response.completed", response=response)]])
    be = OpenAIBackend("gpt-x", "sys", client=NS(responses=responses))
    be.add_user_message("x", None)
    got = []
    res = be.step(get_speed("default"), threading.Event(), StreamCallbacks(on_call=lambda c: got.append(c.id)))
    assert got == ["c1"] and [c.id for c in res.calls] == ["c1"]


class Streaming(Script):
    """A scripted backend that emits its calls through on_call while 'streaming'."""

    def __init__(self, steps, gap=0.15):
        super().__init__(steps)
        self.gap = gap
        self.emitted_at = []

    def step(self, speed, cancel, cb):
        s = self.steps.pop(0)
        if callable(s):
            return s(cancel, cb)
        for c in s.calls:
            if cb.on_call:
                cb.on_call(c)
                self.emitted_at.append(time.perf_counter())
            time.sleep(self.gap)  # the model is still writing
        return s


def test_session_runs_calls_while_model_streams(executor):
    be = Streaming([StepResult([ToolCall("a", "computer", [Action("wait", duration=0.5)]),
                                ToolCall("b", "computer", [Action("click", 5, 5)])], ""),
                    StepResult([], "ok")])
    ev = Events()
    from freefall.session import Session

    s = Session(lambda: be, executor, ev, speed_name=lambda: "fastest",
                foreground=lambda: ForegroundInfo(1, "N", "n.exe"))
    s.submit("x")
    s.wait(5)
    assert ev.replies == ["ok"]
    assert s.stats[0]["pipelined"] == 2
    # the 0.5 s wait ran while the model was still "writing", not after it finished
    assert s.stats[0]["exec_s"] < 0.35


def test_interrupted_turn_reports_actions_already_done(executor):
    started = threading.Event()

    def partial(cancel, cb):
        cb.on_call(ToolCall("a", "computer", [Action("click", 5, 5)]))
        started.set()
        cancel.wait(5)
        return StepResult([], "", cancelled=True)

    be = Streaming([partial, StepResult([], "ok")])
    ev = Events()
    from freefall.session import Session

    s = Session(lambda: be, executor, ev, speed_name=lambda: "fastest",
                foreground=lambda: ForegroundInfo(1, "N", "n.exe"))
    s.submit("open the menu")
    assert started.wait(5)
    s.submit("no, the other one")
    s.wait(5)
    interrupt = next(e for e in be.log if e[0] == "interrupt")
    assert "already done: Click at (5, 5)" in interrupt[1] and "no, the other one" in interrupt[1]


def test_pipelining_can_be_disabled(executor):
    be = Streaming([StepResult([ToolCall("a", "computer", [Action("click", 5, 5)])], ""), StepResult([], "ok")])
    from freefall.session import Session

    s = Session(lambda: be, executor, Events(), speed_name=lambda: "fastest", pipeline=False,
                foreground=lambda: ForegroundInfo(1, "N", "n.exe"))
    s.submit("x")
    s.wait(5)
    assert s.stats[0]["pipelined"] == 0 and be.emitted_at == []


# ----------------------------------------------------------------- UI Automation


class FakeInspector(Inspector):
    available = True

    def __init__(self):
        super().__init__()
        self.acts = []

    def snapshot(self, hwnd, query="", include_text=False, bounds=None):
        els = [
            UIElement(1, "edit", "Email", (100, 100, 500, 130), value="a@b.co", focused=True),
            UIElement(2, "button", "Send", (1200, 700, 1300, 740)),
            UIElement(3, "edit", "Password", (100, 200, 500, 230), value="secret", password=True),
            UIElement(4, "checkbox", "Remember me", (100, 260, 120, 280), checked=False, enabled=False),
        ]
        if query:
            els = [e for e in els if query.lower() in e.name.lower()]
        self.elements = {e.id: e for e in els}
        return els

    def act(self, element_id, action, value=None):
        el = self.get(element_id)
        if action == "set_value" and el.password:
            raise RuntimeError("Refusing to type into a password field")
        self.acts.append((element_id, action, value))
        return f"{action} done"


def test_format_elements_hides_passwords_and_maps_coordinates():
    inspector = FakeInspector()
    els = inspector.snapshot(1)
    text = format_elements(els, lambda x, y: (x // 2, y // 2), header="H")
    assert text.splitlines()[0] == "H"
    assert '#1 edit "Email" value="a@b.co" [focused] @(50,50 200x15)' in text
    assert "secret" not in text and "(password)" in text
    assert "[unchecked]" in text and "[disabled]" in text
    assert "more" in format_elements(els, lambda x, y: (x, y), limit=2)


def test_executor_element_actions(executor):
    executor._inspector = FakeInspector()
    executor.screenshot()
    listing = executor.ui_snapshot()
    assert "UI elements in Notepad (notepad.exe)" in listing and '"Send"' in listing
    r = executor.run(custom_tool_to_action("element_action", {"element": 2, "action": "click"}))
    assert r.ok and "Send" in r.text
    ev = executor.driver.events
    at_press = ev[ev.index(("button", "left", True)) - 1]
    assert at_press[1:] == (1250, 720)  # the element's exact centre, no rounding through the screenshot
    r = executor.run(custom_tool_to_action("element_action", {"element": 1, "action": "set_value", "value": "x@y.z"}))
    assert r.ok and executor.inspector.acts == [(1, "set_value", "x@y.z")]
    r = executor.run(custom_tool_to_action("element_action", {"element": 3, "action": "set_value", "value": "pw"}))
    assert not r.ok and "password" in r.text.lower()
    r = executor.run(custom_tool_to_action("element_action", {"element": 99, "action": "invoke"}))
    assert not r.ok and "ui_elements again" in r.text
    r = executor.run(custom_tool_to_action("ui_elements", {"query": "send"}))
    assert r.ok and '"Send"' in r.text and "Email" not in r.text


def test_ui_list_hidden_for_blocked_apps(executor):
    executor._inspector = FakeInspector()
    executor.foreground = lambda: ForegroundInfo(3, "Vault", "keepass.exe")
    executor.screenshot()
    assert "blocked" in executor.ui_snapshot()


def test_element_tool_validation():
    with pytest.raises(ValueError):
        custom_tool_to_action("element_action", {"element": 0, "action": "click"})
    with pytest.raises(ValueError):
        custom_tool_to_action("element_action", {"element": 2, "action": "explode"})
    with pytest.raises(ValueError):
        custom_tool_to_action("element_action", {"element": 2, "action": "set_value"})
    with pytest.raises(ValueError):
        custom_tool_to_action("element_action", {"element": True, "action": "click"})
    a = custom_tool_to_action("element_action", {"element": 3.0, "action": "toggle"})
    assert a.element_id == 3 and a.element_action == "toggle"


def test_session_attaches_ui_list_to_screenshots(executor):
    executor._inspector = FakeInspector()
    s, be, ev = make(executor, [StepResult([ToolCall("a", "computer", [Action("click", 5, 5)])], ""),
                                StepResult([], "ok")])
    s.speed_name = lambda: "default"  # ui_auto on
    s.submit("x")
    s.wait(5)
    result_text = be.log[1][1][0][2]
    assert "UI elements in Notepad" in result_text and '"Send"' in result_text


def test_unavailable_inspector_is_graceful(executor):
    executor._inspector = Inspector()
    executor.screenshot()
    assert executor.ui_snapshot() == ""
    r = executor.run(custom_tool_to_action("element_action", {"element": 1, "action": "click"}))
    assert not r.ok and "not available" in r.text
