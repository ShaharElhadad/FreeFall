"""The agent session: owns the conversation and the worker thread.

Threads:
  * UI / voice / hook threads call submit(), stop(), pause(), answer_confirmation().
  * One worker thread runs the model <-> action loop.

A new instruction that arrives while the agent is working is a *live
correction*: the in-flight model request is abandoned, any remaining actions in
the current batch are skipped, and the correction is delivered to the model.
"""

from __future__ import annotations

import re
import threading
import time
from enum import Enum
from typing import Callable, Optional

from . import winutil
from .actionlog import ActionLog
from .agent.base import (
    NOT_EXECUTED_FAILED,
    NOT_EXECUTED_INTERRUPTED,
    NOT_EXECUTED_STOPPED,
    Backend,
    CallResult,
    StreamCallbacks,
    ToolCall,
)
from .executor import ActionBlocked, Executor
from .speed import SpeedProfile, get_speed

IDLE_RESET_SECONDS = 15 * 60
OBSERVE_ONLY = {"screenshot", "zoom", "cursor_position", "wait", "ui_list", "trace", "read_page", "annotate"}
# Steps that need no eyes on the screen: in a browser, their result is the page as text.
TEXT_FRIENDLY = {"element", "key", "type", "paste", "navigate", "wait", "read_page", "ui_list", "scroll", "annotate"}


class State(str, Enum):
    IDLE = "idle"
    THINKING = "thinking"
    ACTING = "acting"
    PAUSED = "paused"
    CONFIRMING = "confirming"
    DONE = "done"
    ERROR = "error"


class SessionEvents:
    """Override what you need. Called from the worker thread."""

    def state(self, state: State, detail: str = "") -> None: ...
    def user(self, text: str) -> None: ...
    def note(self, text: str) -> None: ...
    def reply_delta(self, text: str) -> None: ...
    def reply(self, text: str) -> None: ...
    def action(self, description: str) -> None: ...
    def confirm_request(self, summary: str) -> None: ...
    def error(self, message: str) -> None: ...


_YES = re.compile(
    r"^\s*(yes|yeah|yep|sure|ok|okay|go ahead|do it|approve[d]?|confirm(ed)?|send it|"
    r"כן|בטח|אוקיי|אוקי|סבבה|תמשיך|אשר|מאשר|מאשרת|קדימה|יאללה)\b",
    re.IGNORECASE,
)
_NO = re.compile(
    r"^\s*(no|nope|don'?t|stop|cancel|deny|decline|wait|לא|עצור|תעצור|בטל|אל|רגע|חכה)\b",
    re.IGNORECASE,
)
_CONTINUE = re.compile(r"^\s*(continue|resume|go on|carry on|keep going|המשך|תמשיך|להמשיך)\W*$", re.IGNORECASE)


def classify_confirmation(text: str) -> Optional[bool]:
    if _NO.match(text):
        return False
    if _YES.match(text):
        return True
    return None


class Session:
    def __init__(
        self,
        backend_factory: Callable[[], Backend],
        executor: Executor,
        events: SessionEvents,
        *,
        speed_name: Callable[[], str] = lambda: "default",
        attach_screenshots: bool = True,
        max_steps: int = 0,  # 0 = no limit: work until done, stopped or interrupted
        log: Optional[ActionLog] = None,
        pipeline: bool = True,
        foreground: Callable[[], winutil.ForegroundInfo] = winutil.foreground,
    ):
        self._backend_factory = backend_factory
        self.backend: Optional[Backend] = None
        self.executor = executor
        self.events = events
        self.speed_name = speed_name
        self.attach_screenshots = attach_screenshots
        self.max_steps = max_steps
        self.pipeline = pipeline
        self.browser_text_first = True  # in browsers, keyboard/element steps report the page as text
        self.live_view = True  # watch the screen while acting; wait for it to settle; report what happened
        self.describe: Callable = lambda action: action.describe()  # label shown to the user
        self.log = log or ActionLog(enabled=False)
        self.foreground = foreground

        self._lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._cancel = threading.Event()  # abandon the in-flight model request
        self._stop = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._confirm_event = threading.Event()
        self._confirm_answer = False
        self._redirects: list[str] = []
        self._files: list[str] = []  # attached with the newest request, not yet sent
        self._last_activity = 0.0
        self.state = State.IDLE
        self._precise_left = 0
        self._unreported: list[str] = []  # actions done before an interrupted turn
        # Per-step timings of the current/last task (for the benchmark and the log).
        self.stats: list[dict] = []
        self.task_started = 0.0
        self.task_ended = 0.0
        self.executor.should_abort = lambda: self._stop.is_set() or bool(self._redirects)

    # ------------------------------------------------------------------ API

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def submit(self, text: str, files: Optional[list[str]] = None) -> None:
        text = text.strip()
        files = [f for f in (files or []) if f]
        if not text and not files:
            return
        if not text:
            text = "(See the attached files.)"
        with self._lock:
            self.events.user(text)
            self.log.write("user", text=text, files=len(files))
            if files:
                self._files.extend(files)
            if not self.busy:
                self._start(text)
                return
            if self.state == State.CONFIRMING:
                verdict = classify_confirmation(text)
                if verdict is not None:
                    self.answer_confirmation(verdict)
                    return
                # Anything else: decline and treat as a correction.
                self._redirects.append(text)
                self.answer_confirmation(False)
                return
            if self.state == State.PAUSED and _CONTINUE.match(text):
                self.resume()
                return
            self._redirects.append(text)
            self._cancel.set()
            self._abort_stream()
            self.resume()

    def stop(self) -> None:
        with self._lock:
            if not self.busy:
                return
            self._stop.set()
            self._cancel.set()
            self._abort_stream()
            self._resume.set()
            self._confirm_answer = False
            self._confirm_event.set()
        self.log.write("stop")

    def pause(self, reason: str = "") -> None:
        with self._lock:
            if not self.busy or self.state in (State.PAUSED, State.CONFIRMING):
                return
            self._resume.clear()
            self._set_state(State.PAUSED, reason)

    def resume(self) -> None:
        self._resume.set()

    def answer_confirmation(self, approved: bool) -> None:
        self._confirm_answer = approved
        self._confirm_event.set()

    def new_conversation(self) -> None:
        self.stop()
        if self._thread is not None:
            self._thread.join(timeout=5)
        with self._lock:
            if self.backend is not None:
                self.backend.reset()
            self.executor.attachments = []
            self.executor.shapes = {}
            self._files = []
            self.log.new_conversation()
            self._set_state(State.IDLE)

    def wait(self, timeout: Optional[float] = None) -> None:
        t = self._thread
        if t is not None:
            t.join(timeout)

    # ------------------------------------------------------------ internals

    def _abort_stream(self) -> None:
        b = self.backend
        abort = getattr(b, "abort", None)
        if abort:
            abort()

    def _set_state(self, state: State, detail: str = "") -> None:
        self.state = state
        self.events.state(state, detail)

    def _start(self, text: str) -> None:
        self._stop.clear()
        self._cancel.clear()
        self._resume.set()
        self._redirects.clear()
        self.stats = []
        self.task_started = time.perf_counter()
        self.task_ended = 0.0
        self._precise_left = 0
        self.executor.precise = False
        if self.backend is None:
            self.backend = self._backend_factory()
        elif time.time() - self._last_activity > IDLE_RESET_SECONDS:
            self.backend.reset()
            self.executor.attachments = []
            self.executor.shapes = {}
            self.log.new_conversation()
        self._thread = threading.Thread(target=self._run_safe, args=(text,), name="freefall-agent", daemon=True)
        self._thread.start()

    def _take_redirects(self) -> Optional[str]:
        with self._lock:
            if not self._redirects:
                return None
            text = " ".join(self._redirects)
            self._redirects.clear()
            self._cancel.clear()
            return text

    def _wait_if_paused(self) -> None:
        while not self._resume.wait(0.1):
            if self._stop.is_set():
                return
        if self.state == State.PAUSED and not self._stop.is_set():
            self._set_state(State.ACTING)

    def _run_safe(self, text: str) -> None:
        try:
            self._run(text)
        except Exception as e:  # never leave the UI stuck in a busy state
            self.events.error(f"Unexpected error: {e}")
            self._set_state(State.ERROR, str(e))
            self.log.write("error", message=repr(e))
        finally:
            try:
                self.executor.driver.release_all()
            except Exception:
                pass
            self.executor.release_pointer()
            self._last_activity = time.time()
            self.task_ended = time.perf_counter()

    def _context_note(self, frame) -> str:
        fg = self.foreground()
        size = f"{frame.width}x{frame.height}" if frame is not None else "unknown"
        return f"[Screenshot size {size}. Active window: {fg.describe()}. Time: {time.strftime('%A %Y-%m-%d %H:%M')}]"

    def _run(self, text: str) -> None:
        backend = self.backend
        assert backend is not None
        speed = get_speed(self.speed_name())
        self.executor.speed = speed
        self._set_state(State.THINKING)
        frame = self.executor.screenshot()
        note = self._context_note(frame)
        if speed.ui_auto and self.executor.ui_available:
            ui = self.executor.ui_snapshot(limit=80)
            if ui:
                note += "\n" + ui
        if self._unreported:
            note = self._flush_unreported() + "\n" + note
        backend.add_user_message(text, frame, note=note)
        self._send_files(backend)

        steps = 0
        drops = 0  # consecutive turns lost to a dropped connection
        pending: list[ToolCall] = []
        while True:
            if self._stop.is_set():
                break
            self._wait_if_paused()
            if self._stop.is_set():
                break
            redirect = self._take_redirects()
            if redirect:
                if self._unreported:
                    redirect = self._flush_unreported() + " " + redirect
                backend.add_interruption(redirect)
            self._send_files(backend)

            speed = get_speed(self.speed_name())  # speed can change mid-task
            self.executor.speed = speed
            self._set_state(State.THINKING)
            batch = _Batch(self, speed)
            cb = StreamCallbacks(
                on_note=self.events.note,
                on_text=self.events.reply_delta,
                # Pipelining: each action runs as soon as its call is complete,
                # while the model is still writing the rest of the turn.
                on_call=batch.run if self.pipeline else None,
            )
            precise_step = self.executor.precise  # resolution the model saw this step
            t_step = time.perf_counter()
            result = backend.step(speed, self._cancel, cb)

            if result.cancelled:
                done = batch.executed_descriptions()
                if done:  # actions ran before the interruption; the model must know
                    self._unreported.extend(done)
                if self._stop.is_set():
                    break
                continue  # the correction is picked up at the top of the loop
            if result.error and result.retryable and drops < 5:
                drops += 1
                done = batch.executed_descriptions()
                self.log.write("retry", message=result.error, done=done)
                self.events.note(result.error)
                note = "[The connection dropped in the middle of your last turn."
                if done:
                    note += " These actions had already run: " + "; ".join(done) + "."
                backend.add_note(note + " Look at the screen and continue the task.]")
                if self._stop.wait(min(2 * drops, 10)):
                    break
                continue
            drops = 0
            if result.error:
                self.events.error(result.error)
                self.log.write("error", message=result.error)
                self._set_state(State.ERROR, result.error)
                return
            if result.refused:
                msg = result.text or "I can't help with that request."
                self.events.reply(msg)
                self.log.write("refusal", text=msg)
                self._set_state(State.DONE)
                return
            if not result.calls:
                self.stats.append({"step": steps + 1, "model_s": result.model_s,
                                   "first_event_s": result.first_event_s, "exec_s": 0.0, "calls": 0,
                                   "actions": 0, "input_tokens": result.input_tokens,
                                   "output_tokens": result.output_tokens, "final": True})
                self.events.reply(result.text)
                self.log.write("reply", text=result.text)
                self._set_state(State.DONE)
                return

            steps += 1
            if self.max_steps and steps > self.max_steps and not batch.results:
                pending = result.calls
                self.events.error(f"Stopped after {self.max_steps} steps.")
                break

            t_exec = time.perf_counter()
            results = batch.finish(result.calls)
            stat = {
                "step": steps,
                "model_s": result.model_s,
                "first_event_s": result.first_event_s,
                # execution that did not overlap the model's output
                "exec_s": round(time.perf_counter() - t_exec, 3),
                "pipelined": batch.early_count,
                "step_s": round(time.perf_counter() - t_step, 3),
                "ui_s": round(batch.ui_s, 3),
                "calls": len(result.calls),
                "actions": sum(len(c.actions) for c in result.calls),
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "precise": precise_step,
            }
            self.stats.append(stat)
            self.log.write("timing", **stat)
            backend.add_results(results, self._take_redirects())
            if self.max_steps and steps >= self.max_steps:
                self.events.error(f"Stopped after {self.max_steps} steps.")
                break

        # Stopped (or step cap): answer any calls the model is waiting on so
        # the conversation stays valid for a follow-up instruction.
        if pending:
            backend.add_results(
                [self._skipped(c, NOT_EXECUTED_STOPPED) for c in pending], None
            )
        self._set_state(State.IDLE, "Stopped")

    def _send_files(self, backend: Backend) -> None:
        """Read newly attached files and add them to the conversation."""
        with self._lock:
            paths, self._files = self._files, []
        if not paths:
            return
        from .attachments import load_all

        first = len(self.executor.attachments) + 1
        files = load_all(paths)
        self.executor.attachments.extend(a.path for a in files)
        backend.add_files(files, first)

    def _flush_unreported(self) -> str:
        done = "; ".join(self._unreported)
        self._unreported = []
        return f"[Before the interruption you had already done: {done}.]"

    # ------------------------------------------------------------ execution

    def _skipped(self, call: ToolCall, why: str) -> CallResult:
        frame = None
        if getattr(self.backend, "needs_frame_per_computer_call", False) and call.kind == "computer":
            frame = self.executor.screenshot()
        return CallResult(call.id, False, why, frame=frame)

    def _confirm(self, summary: str) -> bool:
        self._confirm_event.clear()
        self._confirm_answer = False
        self._set_state(State.CONFIRMING, summary)
        self.events.confirm_request(summary)
        self.log.write("confirm_request", summary=summary)
        while not self._confirm_event.wait(0.1):
            if self._stop.is_set():
                return False
        approved = self._confirm_answer and not self._stop.is_set()
        self.log.write("confirm_answer", approved=approved)
        self._set_state(State.ACTING)
        return approved

    def _execute(self, calls: list[ToolCall], speed: SpeedProfile) -> list[CallResult]:
        return _Batch(self, speed).finish(calls)


class _Batch:
    """Runs one model turn's calls, in order, possibly while the turn is still
    streaming (`run` per call), then attaches the follow-up screenshot (`finish`)."""

    def __init__(self, session: "Session", speed: SpeedProfile):
        self.s = session
        self.speed = speed
        self.results: dict[str, CallResult] = {}
        self.calls: list[ToolCall] = []
        self.failed = False
        self.acted = False
        self.detail = False
        self.visual = False  # an action that needs a screenshot to check (pointer at coordinates, drawing)
        self.live = None  # the live view, watching the screen while this batch acts
        self.early_count = 0
        self.ui_s = 0.0
        self._finishing = False

    def executed_descriptions(self) -> list[str]:
        out = []
        for c in self.calls:
            r = self.results.get(c.id)
            if r is not None and r.ok and c.kind in ("computer", "action"):
                out.extend(a.describe() for a in c.actions)
        return out

    def run(self, call: ToolCall) -> None:
        if call.id in self.results:
            return
        if not self._finishing:
            self.early_count += 1
        self.calls.append(call)
        self.results[call.id] = self._run_one(call)

    def _run_one(self, call: ToolCall) -> CallResult:
        s = self.s
        if s._stop.is_set():
            return CallResult(call.id, False, NOT_EXECUTED_STOPPED)
        if self.failed:
            return CallResult(call.id, False, NOT_EXECUTED_FAILED)
        if s._redirects:
            return CallResult(call.id, False, NOT_EXECUTED_INTERRUPTED)
        s._wait_if_paused()
        if s._stop.is_set():
            return CallResult(call.id, False, NOT_EXECUTED_STOPPED)

        if call.error:
            self.failed = True
            return CallResult(call.id, False, f"Error: {call.error}")

        if call.kind == "confirm":
            ok = s._confirm(call.summary)
            text = (
                "The user approved. Go ahead."
                if ok
                else "The user declined. Do not take this action; ask what they would like instead."
            )
            return CallResult(call.id, True, text)

        if call.kind not in ("computer", "action"):
            self.failed = True
            return CallResult(call.id, False, "Unknown tool.")

        ack: list[dict] = []
        if call.safety_checks:
            summary = " ".join(c.get("message") or c.get("code") or "" for c in call.safety_checks).strip()
            if not s._confirm(summary or "The model flagged this step for your approval."):
                self.failed = True
                return CallResult(call.id, False, "The user declined the safety check.")
            ack = call.safety_checks

        s._set_state(State.ACTING)
        self._watch()
        res = CallResult(call.id, True, "OK", acknowledged_safety_checks=ack)
        for action in call.actions:
            if s._stop.is_set() or s._redirects:
                res.ok, res.text = False, (NOT_EXECUTED_STOPPED if s._stop.is_set() else NOT_EXECUTED_INTERRUPTED)
                break
            desc = s.describe(action)
            s.events.action(desc)
            s.log.write("action", description=action.describe())
            try:
                r = s.executor.run(action)
            except ActionBlocked as e:
                res.ok, res.text = False, str(e)
                self.failed = True
                break
            except Exception as e:
                res.ok, res.text = False, f"Action failed: {e}"
                self.failed = True
                break
            if action.kind not in OBSERVE_ONLY:
                self.acted = True
            if action.kind not in TEXT_FRIENDLY:
                self.visual = True
            if action.kind in ("path", "zoom", "shape"):
                self.detail = True
            if r.frame is not None:
                res.frame = r.frame
            if r.text and r.text != "OK":
                res.text = r.text
            if not r.ok:
                res.ok = False
                self.failed = True
                break
        return res

    def _watch(self) -> None:
        s = self.s
        if self.live is not None or not s.live_view or not s.attach_screenshots:
            return
        if getattr(s.backend, "needs_frame_per_computer_call", False):
            return  # OpenAI's computer tool takes one screenshot per call; no room for extra frames
        from .screen import LiveView

        self.live = LiveView(s.executor.capturer)
        self.live.start()

    def _stop_watching(self) -> list:
        live, self.live = self.live, None
        return live.stop() if live is not None else []

    def finish(self, calls: list[ToolCall]) -> list[CallResult]:
        self._finishing = True
        for c in calls:
            self.run(c)
        results = [self.results[c.id] for c in calls]

        # Precise mode: full-resolution screenshots for a few steps after
        # drawing or zooming, so fine coordinates map 1:1 to the screen.
        s = self.s
        s._precise_left = 3 if self.detail else max(s._precise_left - 1, 0)
        s.executor.precise = s._precise_left > 0

        computer_results = [r for r, c in zip(results, calls) if c.kind == "computer"]
        screen_results = [r for r, c in zip(results, calls) if c.kind in ("computer", "action")]
        try:
            self._attach_screens(computer_results, screen_results)
        finally:
            self._stop_watching()  # whatever path was taken, the watcher stops with the batch
        return results

    def _moments(self, frames: list, final) -> list:
        """What the live view saw during the actions that is in neither the before nor the after."""
        import io

        from PIL import Image

        from .geometry import FrameGeometry
        from .screen import Frame, encode, moments, signature

        try:
            final_img = Image.open(io.BytesIO(final.jpeg))
            picked = moments(frames, signature(final_img))
        except Exception:
            return []
        out = []
        for t, img in picked:
            geo = FrameGeometry(final.geometry.monitor, img.width, img.height)
            out.append((t, Frame(geo, encode(img, 70), img.width, img.height)))
        return out

    def _text_result(self, last: CallResult) -> bool:
        """Browser, keyboard/element steps only: report the page as text, no screenshot."""
        s = self.s
        if self.visual or not s.browser_text_first or not s.executor.ui_available:
            return False
        from .uia import is_browser

        fg = s.foreground()
        if not is_browser(fg.process):
            return False
        page = s.executor.page_snapshot("interactive", limit_chars=6000)
        if not page:
            return False
        last.text = ((last.text or "OK") + f" Active window: {fg.describe()}. The page now (as text; "
                     "take a screenshot if you need to see it):\n" + page)
        return True

    def _attach_screens(self, computer_results: list[CallResult], screen_results: list[CallResult]) -> None:
        s = self.s
        needs_all = getattr(s.backend, "needs_frame_per_computer_call", False)
        if not screen_results or s._stop.is_set():
            self._stop_watching()
            if needs_all:
                for r in computer_results:
                    if r.frame is None:
                        r.frame = s.executor.screenshot()
            return
        allowed = s.attach_screenshots and getattr(s.backend, "allows_images_in_action_results", True)
        targets = computer_results if needs_all else screen_results
        if not targets:  # OpenAI with only custom-tool calls: function outputs carry no image
            return
        # Attach to the last call that actually ran; "Not executed" texts stay verbatim.
        ran = [r for r in targets if not (r.text or "").startswith("Not executed")]
        last = ran[-1] if ran else targets[-1]
        if not (needs_all or (allowed and self.acted and last.frame is None)):
            return
        if self.acted:
            if s.live_view:
                from .screen import wait_settled

                # continue as soon as the screen is still, rather than after a fixed pause
                wait_settled(s.executor.capturer, max_s=max(self.speed.settle_seconds * 6, 0.6),
                             min_s=min(self.speed.settle_seconds, 0.05))
            else:
                time.sleep(self.speed.settle_seconds)  # let the UI react
        frames = self._stop_watching()
        if not needs_all and self._text_result(last):
            return
        frame = s.executor.screenshot()
        if frames and not needs_all:
            last.moments = self._moments(frames, frame)
        note = f" Screen after these actions is attached. Active window: {s.foreground().describe()}."
        if self.speed.ui_auto and s.executor.ui_available and self.acted:
            t0 = time.perf_counter()
            ui = s.executor.ui_snapshot(limit=80)
            self.ui_s = time.perf_counter() - t0
            if ui:
                note += "\n" + ui
        if needs_all:
            for r in computer_results:
                if r.frame is None:
                    r.frame = frame
            if ran:
                last.text = (last.text or "OK") + note
        elif last.frame is None:
            last.frame = frame
            last.text = (last.text or "OK") + note
