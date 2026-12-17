"""Backends against fake SDK clients: request shape, parsing, and results."""

import json
import threading
from types import SimpleNamespace as NS

import pytest

from freefall.agent.anthropic_backend import AnthropicBackend, member_to_action
from freefall.agent.base import CallResult, StreamCallbacks, system_prompt
from freefall.agent.openai_backend import OpenAIBackend, openai_action_to_action
from freefall.geometry import FrameGeometry, Rect
from freefall.screen import Frame
from freefall.speed import get_speed

FRAME = Frame(FrameGeometry(Rect(0, 0, 100, 100), 100, 100), b"\xff\xd8jpeg", 100, 100)


# ----------------------------------------------------------------- Anthropic


class FakeStream:
    def __init__(self, events, final):
        self.events, self.final = events, final

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self.events)

    def get_final_message(self):
        return self.final

    def close(self):
        pass


class FakeAnthropic:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        self.requests.append(json.loads(json.dumps(kw, default=lambda o: o.__dict__)))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def tool_use(id, name, inp, toolset="computer"):
    return NS(type="tool_use", id=id, name=name, input=inp, toolset_name=toolset)


def msg(content, stop="tool_use"):
    return NS(content=content, stop_reason=stop, usage=None)


def test_member_to_action():
    a = member_to_action("left_click", {"coordinate": [10, 20], "text": "shift"})
    assert (a.kind, a.x, a.y, a.button, a.modifiers) == ("click", 10, 20, "left", ["shift"])
    a = member_to_action("scroll", {"scroll_direction": "up", "scroll_amount": 5})
    assert a.scroll_y == -5 and not a.has_point
    a = member_to_action("left_click_drag", {"start_coordinate": [1, 2], "coordinate": [3, 4]})
    assert a.path == [(1, 2), (3, 4)]
    assert member_to_action("key", {"text": "ctrl+s", "repeat": 2}).repeat == 2
    assert member_to_action("zoom", {"region": [0, 0, 10, 10]}).region == (0, 0, 10, 10)
    with pytest.raises(ValueError):
        member_to_action("teleport", {})


def test_anthropic_request_shape_and_results():
    fake = FakeAnthropic([
        FakeStream(
            [NS(type="thinking", thinking="Opening Notepad"), NS(type="text", text="")],
            msg([
                NS(type="thinking", thinking="Opening Notepad", signature="sig"),
                tool_use("t1", "key", {"text": "win"}),
                tool_use("t2", "type", {"text": "notepad\n"}),
                tool_use("t3", "confirm_action", {"summary": "Send it"}, toolset=None),
            ]),
        ),
        FakeStream([NS(type="text", text="Done.")], msg([NS(type="text", text="Done.")], "end_turn")),
    ])
    be = AnthropicBackend("claude-opus-5-5", "sys", client=fake)
    be.add_user_message("open notepad", FRAME, note="[ctx]")
    notes = []
    res = be.step(get_speed("fastest"), threading.Event(), StreamCallbacks(on_note=notes.append))
    req = fake.requests[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["tools"][0] == {"type": "computer_toolset_20260801"}
    names = [t.get("name") for t in req["tools"][1:]]
    assert names == ["draw_path", "paste_text", "ui_elements", "element_action", "show_on_screen", "read_page",
                     "navigate",
                     "trace_shape", "draw_shape", "confirm_action"]
    assert all(t.get("eager_input_streaming") for t in req["tools"][1:])
    assert req["thinking"] == {"type": "adaptive", "display": "updates"}
    assert req["output_config"] == {"effort": "low"}
    assert req["speed"] == "fast"
    assert req["fallbacks"] == "default"
    assert set(req["betas"]) == {"thinking-display-updates-2026-08-18", "server-side-fallback-2026-07-01"}
    first = req["messages"][0]["content"]
    assert first[0]["type"] == "image" and first[1]["text"].startswith("[ctx]")
    assert notes == ["Opening Notepad"]
    assert [c.kind for c in res.calls] == ["computer", "computer", "confirm"]
    assert res.calls[2].summary == "Send it"

    be.add_results([
        CallResult("t1", True),
        CallResult("t2", True, "OK", frame=FRAME),
        CallResult("t3", True, "approved"),
    ], "actually use WordPad")
    last = be.messages[-1]["content"]
    assert [b.get("toolset_name") for b in last[:3]] == ["computer", "computer", None]
    assert last[1]["content"][1]["type"] == "image"
    assert last[3]["type"] == "text" and "WordPad" in last[3]["text"]
    # nothing private leaks into the payload
    assert all(set(b) <= {"type", "tool_use_id", "content", "is_error", "toolset_name", "text"} for b in last)

    res = be.step(get_speed("default"), threading.Event(), StreamCallbacks())
    assert res.calls == [] and res.text == "Done."
    assert "speed" not in fake.requests[1]


def test_anthropic_refusal_and_cancel():
    fake = FakeAnthropic([FakeStream([], msg([], "refusal"))])
    be = AnthropicBackend("claude-opus-5-5", "sys", client=fake)
    be.add_user_message("x", None)
    assert be.step(get_speed("default"), threading.Event(), StreamCallbacks()).refused
    assert be.messages[-1]["role"] == "user"

    cancel = threading.Event()
    cancel.set()
    fake.replies = [FakeStream([NS(type="text", text="a")], msg([]))]
    assert be.step(get_speed("default"), cancel, StreamCallbacks()).cancelled


def test_anthropic_older_model_skips_new_features():
    fake = FakeAnthropic([FakeStream([], msg([NS(type="text", text="hi")], "end_turn"))])
    be = AnthropicBackend("claude-haiku-5-5", "sys", client=fake)
    be.add_user_message("x", None)
    be.step(get_speed("default"), threading.Event(), StreamCallbacks())
    req = fake.requests[0]
    assert "fallbacks" not in req and "betas" not in req
    assert req["thinking"] == {"type": "adaptive"}


def test_anthropic_strips_auto_images_when_rejected():
    import anthropic
    import httpx2

    def bad_request(text):
        r = httpx2.Response(400, request=httpx2.Request("POST", "https://x"), json={"error": {"message": text}})
        return anthropic.BadRequestError(text, response=r, body=None)

    fake = FakeAnthropic([
        FakeStream([], msg([tool_use("t1", "left_click", {"coordinate": [1, 1]})])),
        bad_request("image content is not supported in this tool result"),
        FakeStream([], msg([NS(type="text", text="ok")], "end_turn")),
    ])
    be = AnthropicBackend("claude-opus-5-5", "sys", client=fake)
    be.add_user_message("x", None)
    be.step(get_speed("default"), threading.Event(), StreamCallbacks())
    be.add_results([CallResult("t1", True, frame=FRAME)], None)
    res = be.step(get_speed("default"), threading.Event(), StreamCallbacks())
    assert res.text == "ok"
    assert be.allows_images_in_action_results is False
    sent = fake.requests[-1]["messages"][-1]["content"][0]["content"]
    assert all(c["type"] != "image" for c in sent)


# -------------------------------------------------------------------- OpenAI


class FakeResponses:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def create(self, **kw):
        self.requests.append(kw)
        return iter(self.replies.pop(0))


def test_openai_action_conversion():
    a = openai_action_to_action(NS(type="click", x=5, y=6, button="right", keys=["SHIFT"]))
    assert (a.kind, a.button, a.modifiers) == ("click", "right", ["shift"])
    a = openai_action_to_action({"type": "scroll", "x": 1, "y": 1, "scroll_x": 0, "scroll_y": 250})
    assert a.scroll_y == 2
    a = openai_action_to_action({"type": "keypress", "keys": ["CTRL", "L"]})
    assert a.combo == "CTRL+L"
    a = openai_action_to_action({"type": "drag", "path": [{"x": 1, "y": 2}, {"x": 3, "y": 4}]})
    assert a.path == [(1, 2), (3, 4)]


def test_openai_round_trip():
    response = NS(id="resp_1", output=[
        NS(type="reasoning"),
        NS(type="computer_call", call_id="c1", action=None,
           actions=[{"type": "click", "x": 1, "y": 2, "button": "left"}, {"type": "type", "text": "hi"}],
           pending_safety_checks=[NS(id="s1", code="x", message="Check this")]),
        NS(type="function_call", call_id="f1", name="confirm_action", arguments='{"summary": "Pay $5"}'),
    ])
    responses = FakeResponses([[
        NS(type="response.reasoning_summary_text.delta", delta="Clicking"),
        NS(type="response.completed", response=response),
    ]])
    be = OpenAIBackend("gpt-x", "sys", client=NS(responses=responses))
    be.add_user_message("do it", FRAME)
    notes = []
    res = be.step(get_speed("fast"), threading.Event(), StreamCallbacks(on_note=notes.append))
    kw = responses.requests[0]
    assert kw["tools"][0] == {"type": "computer"}
    assert kw["reasoning"]["effort"] == "low" and "previous_response_id" not in kw
    assert notes == ["Clicking"]
    assert [c.kind for c in res.calls] == ["computer", "confirm"]
    assert len(res.calls[0].actions) == 2 and res.calls[0].safety_checks[0]["id"] == "s1"

    be.add_results([
        CallResult("c1", True, frame=FRAME, acknowledged_safety_checks=res.calls[0].safety_checks),
        CallResult("f1", True, "approved"),
    ], None)
    out = be.pending
    assert out[0]["type"] == "computer_call_output"
    assert out[0]["output"]["image_url"].startswith("data:image/jpeg;base64,")
    assert out[0]["acknowledged_safety_checks"][0]["id"] == "s1"
    assert out[1] == {"type": "function_call_output", "call_id": "f1", "output": "approved"}
    assert be.prev_id == "resp_1"


def test_openai_requires_frames():
    be = OpenAIBackend("gpt-x", "sys", client=NS(responses=None))
    be._kinds = {"c1": "computer"}
    with pytest.raises(ValueError):
        be.add_results([CallResult("c1", True)], None)


def test_system_prompt_mentions_confirm_only_when_enabled():
    assert "confirm_action" in system_prompt(os_name="Windows", confirm=True, auto_screenshot=True)
    assert "confirm_action" not in system_prompt(os_name="Windows", confirm=False, auto_screenshot=False)
