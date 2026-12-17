"""The live view: watching the screen while the agent acts."""

import threading
import time

from PIL import Image, ImageDraw

from freefall.actions import Action
from freefall.agent.base import StepResult, ToolCall
from freefall.geometry import Rect
from freefall.screen import LiveView, ScreenCapturer, moments, signature, wait_settled
from tests.test_session import make


class ChangingScreen:
    """A fake screen: blank, then a dialog for a moment, then a final state."""

    def __init__(self):
        self.t0 = time.monotonic()
        self.rect = Rect(0, 0, 1280, 720)

    def __call__(self):
        t = time.monotonic() - self.t0
        img = Image.new("RGB", (1280, 720), (240, 240, 240))
        d = ImageDraw.Draw(img)
        if 0.25 < t < 0.6:
            d.rectangle((300, 200, 980, 520), fill=(30, 30, 30))  # a dialog that comes and goes
        if t >= 0.6:
            d.rectangle((0, 0, 1280, 80), fill=(47, 111, 235))  # the final page header
        return img, self.rect


def test_moments_find_what_came_and_went():
    screen = ChangingScreen()
    lv = LiveView(ScreenCapturer(1, grab_fn=screen), fps=20)
    lv.start()
    time.sleep(0.9)
    frames = lv.stop()
    final_img, _ = screen()
    picked = moments(frames, signature(final_img))
    assert len(frames) >= 8
    assert len(picked) == 1 and 0.2 < picked[0][0] < 0.7  # the dialog moment


def test_nothing_reported_when_nothing_happened_in_between():
    still = lambda: (Image.new("RGB", (640, 360), "white"), Rect(0, 0, 640, 360))  # noqa: E731
    lv = LiveView(ScreenCapturer(1, grab_fn=still), fps=20)
    lv.start()
    time.sleep(0.3)
    assert moments(lv.stop(), signature(still()[0])) == []


def test_wait_settled_returns_early_on_a_still_screen():
    still = lambda: (Image.new("RGB", (640, 360), "white"), Rect(0, 0, 640, 360))  # noqa: E731
    took = wait_settled(ScreenCapturer(1, grab_fn=still), max_s=2.0, min_s=0.0, interval=0.02)
    assert took < 0.5


def test_session_reports_moments_with_the_screenshot(fake_screen, executor):
    screen = ChangingScreen()
    executor.capturer = ScreenCapturer(1, grab_fn=screen)
    step = StepResult([ToolCall("a", "computer", [Action("wait", duration=0.0), Action("click", 5, 5),
                                                  Action("wait", duration=0.8)])], "")
    s, be, ev = make(executor, [step, StepResult([], "ok")])
    seen = {}
    orig = be.add_results

    def capture(results, user_text):
        seen["moments"] = results[0].moments
        orig(results, user_text)

    be.add_results = capture
    s.submit("go")
    s.wait(10)
    assert ev.replies == ["ok"]
    assert seen["moments"] and seen["moments"][0][1].width <= 640
    assert threading.active_count() < 20  # the watcher thread is gone


def test_claude_gets_the_moments_before_the_final_screenshot():
    from freefall.agent.anthropic_backend import AnthropicBackend
    from freefall.agent.base import CallResult
    from tests.test_backends import FRAME, FakeAnthropic

    be = AnthropicBackend("claude-opus-5-5", "sys", client=FakeAnthropic([]))
    be.add_user_message("x", None)
    be.messages.append({"role": "assistant", "content": []})
    be.add_results([CallResult("c1", True, "OK", frame=FRAME, moments=[(0.4, FRAME)])], None)
    content = be.messages[-1]["content"][0]["content"]
    kinds = [c["type"] for c in content]
    assert kinds == ["text", "text", "image", "text", "image"]
    assert "+0.4s" in content[1]["text"] and "act on this one" in content[3]["text"]
