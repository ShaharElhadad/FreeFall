"""OpenAI backend: Responses API + the `computer` tool."""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Optional

from ..actions import Action, KeyParseError, parse_combo
from ..screen import Frame
from ..speed import SpeedProfile
from .base import (
    ACTION_TOOLS,
    CONFIRM_TOOL_DESCRIPTION,
    CONFIRM_TOOL_NAME,
    CONFIRM_TOOL_SCHEMA,
    Backend,
    CallResult,
    StepResult,
    TRANSIENT_STATUS,
    StreamCallbacks,
    ToolCall,
    custom_tool_to_action,
    wait_before_retry,
)

SCROLL_PIXELS_PER_CLICK = 100


def _get(obj: Any, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _mods(keys) -> list[str]:
    if not keys:
        return []
    try:
        mods, _ = parse_combo(list(keys))
    except KeyParseError:
        return []
    return mods


def openai_action_to_action(a: Any) -> Action:
    t = _get(a, "type")
    x, y = _get(a, "x"), _get(a, "y")
    mods = _mods(_get(a, "keys"))
    if t == "click":
        button = {"wheel": "middle"}.get(_get(a, "button", "left"), _get(a, "button", "left"))
        return Action("click", x, y, button=button, modifiers=mods)
    if t == "double_click":
        return Action("double_click", x, y, modifiers=mods)
    if t == "move":
        return Action("move", x, y, modifiers=mods)
    if t == "drag":
        path = [(float(_get(p, "x")), float(_get(p, "y"))) for p in (_get(a, "path") or [])]
        return Action("drag", path=path, modifiers=mods)
    if t == "scroll":
        def clicks(px: int) -> int:
            if not px:
                return 0
            n = max(1, round(abs(px) / SCROLL_PIXELS_PER_CLICK))
            return n if px > 0 else -n

        return Action("scroll", x, y, scroll_x=clicks(_get(a, "scroll_x", 0) or 0),
                      scroll_y=clicks(_get(a, "scroll_y", 0) or 0), modifiers=mods)
    if t == "keypress":
        keys = list(_get(a, "keys") or [])
        return Action("key", combo="+".join(keys))
    if t == "type":
        return Action("type", text=_get(a, "text", ""))
    if t == "wait":
        return Action("wait", duration=1.0)
    if t == "screenshot":
        return Action("screenshot")
    raise ValueError(f"unsupported computer action: {t}")


class OpenAIBackend(Backend):
    name = "OpenAI"
    # Every computer_call_output must carry a screenshot.
    needs_frame_per_computer_call = True

    def __init__(self, model: str, system: str, api_key: Optional[str] = None, client=None,
                 confirm_tool: bool = True):
        if client is None:
            import openai

            client = openai.OpenAI(api_key=api_key) if api_key else openai.OpenAI()
        self.client = client
        self.model = model
        self.system = system
        self.tools: list[dict] = [{"type": "computer"}]
        for name, (desc, schema) in ACTION_TOOLS.items():
            self.tools.append({"type": "function", "name": name, "description": desc,
                               "parameters": schema, "strict": False})
        if confirm_tool:
            self.tools.append({
                "type": "function",
                "name": CONFIRM_TOOL_NAME,
                "description": CONFIRM_TOOL_DESCRIPTION,
                "parameters": CONFIRM_TOOL_SCHEMA,
                "strict": True,
            })
        self.prev_id: Optional[str] = None
        self.pending: list[dict] = []
        self._reasoning_effort_override: Optional[str] = None
        self._reasoning_ok = True
        self._kinds: dict[str, str] = {}
        self._stream = None
        self._emitted = False

    def reset(self) -> None:
        self.prev_id = None
        self.pending = []

    @staticmethod
    def _user_msg(text: str) -> dict:
        return {"role": "user", "content": [{"type": "input_text", "text": text}]}

    def add_user_message(self, text: str, frame: Optional[Frame], note: str = "") -> None:
        # The first screenshot is requested through the tool, so that every
        # image the model reasons about is in the tool's coordinate space.
        body = text if not note else f"{note}\n\n{text}"
        self.pending.append(self._user_msg(body))

    def add_interruption(self, user_text: str) -> None:
        self.pending.append(self._user_msg(f"[Live correction from the user] {user_text}"))

    def add_note(self, text: str) -> None:
        self.pending.append(self._user_msg(text))

    def add_files(self, files: list, first_index: int = 1) -> None:
        from ..attachments import summary, text_block

        if not files:
            return
        content: list[dict] = [{"type": "input_text", "text": summary(files, first_index)}]
        for a in files:
            if a.kind == "image":
                content.append({"type": "input_image", "image_url": a.data_url})
            elif a.kind == "pdf":
                content.append({"type": "input_file", "filename": a.name, "file_data": a.data_url})
            elif a.kind == "text":
                content.append({"type": "input_text", "text": text_block(a)})
        self.pending.append({"role": "user", "content": content})

    def add_results(self, results: list[CallResult], user_text: Optional[str]) -> None:
        notes: list[str] = []
        for r in results:
            kind = self._kinds.get(r.call_id, "computer")
            if kind == "computer":
                if r.frame is None:
                    raise ValueError("OpenAI computer_call_output requires a screenshot")
                item: dict = {
                    "type": "computer_call_output",
                    "call_id": r.call_id,
                    "output": {"type": "computer_screenshot", "image_url": r.frame.data_url},
                }
                if r.acknowledged_safety_checks:
                    item["acknowledged_safety_checks"] = r.acknowledged_safety_checks
                self.pending.append(item)
                if not r.ok or (r.text and r.text not in ("OK", "Screenshot taken.")):
                    notes.append(r.text)
            else:
                self.pending.append({"type": "function_call_output", "call_id": r.call_id, "output": r.text})
        if notes:
            self.pending.append(self._user_msg("Action notes: " + " | ".join(notes)))
        if user_text:
            self.add_interruption(user_text)

    def abort(self) -> None:
        s = self._stream
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    def step(self, speed: SpeedProfile, cancel: threading.Event, cb: StreamCallbacks) -> StepResult:
        import openai

        fixes = transient = 0
        while True:
            self._emitted = False
            try:
                result = self._step_once(speed, cancel, cb)
            except openai.AuthenticationError:
                return StepResult([], "", error="OpenAI API key missing or invalid. Open Settings to add one.")
            except openai.BadRequestError as e:
                msg = str(e).lower()
                fixes += 1
                if fixes <= 4 and self._reasoning_ok and "reasoning" in msg:
                    if self._reasoning_effort_override is None and "effort" in msg:
                        self._reasoning_effort_override = "low"
                    else:
                        self._reasoning_ok = False
                    continue
                return StepResult([], "", error=f"The request was rejected: {e.message}")
            except openai.APIStatusError as e:
                if e.status_code not in TRANSIENT_STATUS:
                    return StepResult([], "", error=f"OpenAI API error {e.status_code}: {e.message}")
                result = StepResult([], "", error=f"OpenAI is busy ({e.status_code})")
            except openai.APIError as e:
                if cancel.is_set():
                    return StepResult([], "", cancelled=True)
                result = StepResult([], "", error=f"Connection problem ({type(e).__name__})")
            except Exception:
                if cancel.is_set():
                    return StepResult([], "", cancelled=True)
                raise
            if not result.error or not result.retryable and not self._transient_text(result.error):
                return result
            if cancel.is_set():
                return StepResult([], "", cancelled=True)
            if self._emitted:
                return StepResult([], "", error=result.error, retryable=True)
            if transient >= 10:
                return StepResult([], "", error=f"{result.error}. Tried for several minutes; please try again later.")
            if not wait_before_retry(transient, cancel, cb, result.error):
                return StepResult([], "", cancelled=True)
            transient += 1

    @staticmethod
    def _transient_text(error: str) -> bool:
        e = error.lower()
        return any(w in e for w in ("busy", "connection", "overloaded", "server_error", "server error",
                                    "rate limit", "timeout", "temporarily", "stream error", "no response"))

    def _step_once(self, speed: SpeedProfile, cancel: threading.Event, cb: StreamCallbacks) -> StepResult:
        kw: dict = dict(
            model=self.model,
            instructions=self.system,
            input=self.pending,
            tools=self.tools,
            truncation="auto",
            stream=True,
        )
        if self.prev_id:
            kw["previous_response_id"] = self.prev_id
        if self._reasoning_ok:
            kw["reasoning"] = {
                "effort": self._reasoning_effort_override or speed.openai_effort,
                "summary": "auto",
            }
        response = None
        failure: Optional[str] = None
        self._kinds = {}
        t0 = time.perf_counter()
        first: Optional[float] = None
        stream = self.client.responses.create(**kw)
        self._stream = stream
        try:
            for event in stream:
                if first is None:
                    first = time.perf_counter() - t0
                if cancel.is_set():
                    break
                et = _get(event, "type")
                if et == "response.output_text.delta":
                    cb.on_text(_get(event, "delta", ""))
                elif et == "response.reasoning_summary_text.delta":
                    cb.on_note(_get(event, "delta", ""))
                elif et == "response.output_item.done" and cb.on_call is not None:
                    call = self._item_to_call(_get(event, "item"))
                    if call is not None:
                        self._emitted = True
                        cb.on_call(call)
                elif et == "response.completed":
                    response = _get(event, "response")
                elif et in ("response.failed", "response.incomplete"):
                    response = _get(event, "response")
                    err = _get(response, "error")
                    failure = _get(err, "message") or et
                elif et == "error":
                    failure = _get(event, "message") or "stream error"
        finally:
            self._stream = None
            try:
                stream.close()
            except Exception:
                pass
        if cancel.is_set():
            return StepResult([], "", cancelled=True)  # keep `pending` for the retry
        if response is None:
            return StepResult([], "", error=failure or "No response from the model.")
        if failure and not _get(response, "output"):
            return StepResult([], "", error=failure)
        self.prev_id = _get(response, "id")
        self.pending = []
        result = self._parse(response)
        result.first_event_s = first
        result.model_s = time.perf_counter() - t0
        usage = _get(response, "usage")
        if usage is not None:
            result.input_tokens = _get(usage, "input_tokens")
            result.output_tokens = _get(usage, "output_tokens")
        return result

    def _item_to_call(self, item) -> Optional[ToolCall]:
        """One complete output item -> ToolCall, or None (also used mid-stream)."""
        it = _get(item, "type")
        if it == "computer_call":
            call_id = _get(item, "call_id")
            self._kinds[call_id] = "computer"
            raw = _get(item, "actions") or ([_get(item, "action")] if _get(item, "action") else [])
            checks = [
                {"id": _get(c, "id"), "code": _get(c, "code"), "message": _get(c, "message")}
                for c in (_get(item, "pending_safety_checks") or [])
            ]
            try:
                return ToolCall(call_id, "computer", [openai_action_to_action(a) for a in raw], safety_checks=checks)
            except (ValueError, TypeError) as e:
                return ToolCall(call_id, "computer", error=str(e), safety_checks=checks)
        if it == "function_call":
            call_id = _get(item, "call_id")
            name = _get(item, "name")
            self._kinds[call_id] = "function"
            try:
                args = json.loads(_get(item, "arguments") or "{}")
            except ValueError as e:
                return ToolCall(call_id, "unknown" if name not in ACTION_TOOLS and name != CONFIRM_TOOL_NAME
                                else ("action" if name in ACTION_TOOLS else "confirm"), error=f"bad arguments: {e}")
            if name in ACTION_TOOLS:
                try:
                    return ToolCall(call_id, "action", [custom_tool_to_action(name, args)])
                except (ValueError, TypeError, AttributeError) as e:
                    return ToolCall(call_id, "action", error=str(e))
            if name == CONFIRM_TOOL_NAME:
                summary = args.get("summary") if isinstance(args, dict) else None
                if not isinstance(summary, str) or not summary.strip():
                    return ToolCall(call_id, "confirm", error="summary must be a non-empty string")
                return ToolCall(call_id, "confirm", summary=summary.strip())
            return ToolCall(call_id, "unknown", error=f"Unknown tool {name}")
        return None

    def _parse(self, response) -> StepResult:
        calls: list[ToolCall] = []
        texts: list[str] = []
        for item in _get(response, "output") or []:
            call = self._item_to_call(item)
            if call is not None:
                calls.append(call)
            elif _get(item, "type") == "message":
                for part in _get(item, "content") or []:
                    if _get(part, "type") == "output_text":
                        texts.append(_get(part, "text", ""))
                    elif _get(part, "type") == "refusal":
                        return StepResult([], _get(part, "refusal", ""), refused=True)
        return StepResult(calls, "".join(texts).strip())
