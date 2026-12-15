"""The session loop with a scripted backend and a recording input driver."""

import threading
import time

from freefall.actions import Action
from freefall.agent.base import (
    NOT_EXECUTED_FAILED,
    NOT_EXECUTED_INTERRUPTED,
    Backend,
    StepResult,
    ToolCall,
)
from freefall.session import Session, SessionEvents, State, classify_confirmation
from freefall.winutil import ForegroundInfo


class Script(Backend):
    """Replays scripted steps. A step can be a callable(cancel) -> StepResult."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.log = []

    def reset(self):
        self.log.append(("reset",))

    def add_user_message(self, text, frame, note=""):
        self.log.append(("user", text, frame is not None))

    def step(self, speed, cancel, cb):
        s = self.steps.pop(0)
        return s(cancel) if callable(s) else s

    def add_results(self, results, user_text):
        self.log.append(("results", [(r.call_id, r.ok, r.text, r.frame is not None) for r in results], user_text))

    def add_interruption(self, user_text):
        self.log.append(("interrupt", user_text))


class Events(SessionEvents):
    def __init__(self):
        self.states, self.replies, self.errors, self.actions, self.confirms = [], [], [], [], []

    def state(self, state, detail=""):
        self.states.append(state)

    def reply(self, text):
        self.replies.append(text)

    def error(self, message):
        self.errors.append(message)

    def action(self, d):
        self.actions.append(d)

    def confirm_request(self, s):
        self.confirms.append(s)


def make(executor, steps, **kw):
    be = Script(steps)
    ev = Events()
    s = Session(lambda: be, executor, ev, speed_name=lambda: "fastest",
                foreground=lambda: ForegroundInfo(1, "Notepad", "notepad.exe"), **kw)
    return s, be, ev


def click(id, x=10, y=10):
    return ToolCall(id, "computer", [Action("click", x, y)])


def test_happy_path_attaches_screenshot_after_batch(executor):
    s, be, ev = make(executor, [
        StepResult([click("a"), ToolCall("b", "computer", [Action("type", text="hi")])], ""),
        StepResult([], "All done."),
    ])
    s.submit("write hi")
    s.wait(5)
    assert ev.replies == ["All done."]
    assert be.log[0] == ("user", "write hi", True)
    results = be.log[1][1]
    assert [(r[0], r[1]) for r in results] == [("a", True), ("b", True)]
    assert results[0][3] is False and results[1][3] is True  # screenshot on the last result
    assert "Screen after these actions" in results[1][2]
    assert ev.states[-1] == State.DONE


def test_failure_skips_rest_of_batch(executor):
    s, be, ev = make(executor, [
        StepResult([ToolCall("a", "computer", [Action("key", combo="ctrl+banana")]), click("b")], ""),
        StepResult([], "Could not."),
    ])
    s.submit("x")
    s.wait(5)
    results = be.log[1][1]
    assert results[0][1] is False and "unknown key" in results[0][2]
    assert results[1][:3] == ("b", False, NOT_EXECUTED_FAILED)


def test_live_correction_during_model_call(executor):
    started = threading.Event()

    def slow(cancel):
        started.set()
        assert cancel.wait(5)
        return StepResult([], "", cancelled=True)

    s, be, ev = make(executor, [slow, StepResult([], "Switched to the new plan.")])
    s.submit("open chrome")
    assert started.wait(5)
    s.submit("no, open edge")
    s.wait(5)
    assert ("interrupt", "no, open edge") in be.log
    assert ev.replies == ["Switched to the new plan."]


def test_live_correction_between_actions(executor):
    s, be, ev = make(executor, [
        StepResult([ToolCall("a", "computer", [Action("wait", duration=0.3)]), click("b")], ""),
        StepResult([], "ok"),
    ])
    s.submit("x")
    time.sleep(0.1)
    s.submit("stop that, do y")
    s.wait(5)
    results_entry = next(e for e in be.log if e[0] == "results")
    assert results_entry[1][1][:3] == ("b", False, NOT_EXECUTED_INTERRUPTED)
    assert results_entry[2] == "stop that, do y"


def test_stop_answers_pending_calls(executor):
    def slow(cancel):
        cancel.wait(5)
        return StepResult([], "", cancelled=True)

    s, be, ev = make(executor, [slow])
    s.submit("x")
    time.sleep(0.1)
    s.stop()
    s.wait(5)
    assert not s.busy
    assert ev.states[-1] == State.IDLE
    assert executor.driver.events[-1] == ("release_all",)


def test_confirmation_by_voice(executor):
    s, be, ev = make(executor, [
        StepResult([ToolCall("c", "confirm", summary="Send the email to Dana")], ""),
        StepResult([], "Sent."),
    ])
    s.submit("email dana")
    for _ in range(100):
        if ev.confirms:
            break
        time.sleep(0.02)
    assert ev.confirms == ["Send the email to Dana"]
    s.submit("כן, תשלח")
    s.wait(5)
    results = be.log[1][1]
    assert results[0][1] is True and "approved" in results[0][2]


def test_confirmation_decline_with_new_instruction(executor):
    s, be, ev = make(executor, [
        StepResult([ToolCall("c", "confirm", summary="Buy it")], ""),
        StepResult([], "Okay."),
    ])
    s.submit("buy")
    for _ in range(100):
        if ev.confirms:
            break
        time.sleep(0.02)
    s.submit("make it the blue one instead")
    s.wait(5)
    entry = be.log[1]
    assert "declined" in entry[1][0][2]
    assert entry[2] == "make it the blue one instead"


def test_pause_and_continue(executor):
    s, be, ev = make(executor, [
        StepResult([ToolCall("a", "computer", [Action("wait", duration=0.2)]), click("b")], ""),
        StepResult([], "ok"),
    ])
    s.submit("x")
    time.sleep(0.05)
    s.pause("user moved the mouse")
    time.sleep(0.4)
    assert s.state == State.PAUSED and s.busy
    s.submit("continue")
    s.wait(5)
    assert ev.replies == ["ok"]


def test_blocked_app_is_reported(executor):
    executor.foreground = lambda: ForegroundInfo(2, "Vault", "keepass.exe")
    s, be, ev = make(executor, [StepResult([click("a")], ""), StepResult([], "ok")])
    s.submit("x")
    s.wait(5)
    assert "blocked" in be.log[1][1][0][2]


def test_error_and_refusal(executor):
    s, be, ev = make(executor, [StepResult([], "", error="bad key")])
    s.submit("x")
    s.wait(5)
    assert ev.errors == ["bad key"] and ev.states[-1] == State.ERROR
    s, be, ev = make(executor, [StepResult([], "", refused=True)])
    s.submit("x")
    s.wait(5)
    assert ev.replies and ev.states[-1] == State.DONE


def test_step_cap_stops_without_extra_model_call(executor):
    s, be, ev = make(executor, [StepResult([click("a")], ""), StepResult([click("b")], "")], max_steps=1)
    s.submit("x")
    s.wait(5)
    assert ev.errors and be.log[-1][0] == "results" and be.log[-1][1][0][0] == "a"
    assert len(be.steps) == 1  # the second step was never requested


def test_frames_for_every_computer_call_when_required(executor):
    s, be, ev = make(executor, [StepResult([click("a"), click("b")], ""), StepResult([], "ok")])
    be.needs_frame_per_computer_call = True
    s.submit("x")
    s.wait(5)
    assert all(r[3] for r in be.log[1][1])


def test_classify_confirmation():
    assert classify_confirmation("yes please") is True
    assert classify_confirmation("Go ahead") is True
    assert classify_confirmation("כן") is True
    assert classify_confirmation("no") is False
    assert classify_confirmation("לא, רגע") is False
    assert classify_confirmation("make it blue") is None
