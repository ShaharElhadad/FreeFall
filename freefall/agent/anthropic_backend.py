"""Claude backend: Messages API + the `computer_toolset_20260801` toolset."""

from __future__ import annotations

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

# Long tasks: only the newest screenshots stay in the conversation. Older ones
# become a short text, removed a few at a time so the prompt cache survives.
KEEP_IMAGES = 4
PRUNE_SLACK = 4
KEEP_RECENT_TURNS = 12  # when the context is full anyway, keep this many recent steps
REMOVED_IMAGE = "[earlier screenshot removed to save space]"

BETA_THINKING_UPDATES = "thinking-display-updates-2026-08-18"
BETA_FALLBACK = "server-side-fallback-2026-07-01"

# Models that accept server-side `fallbacks` and `display: "updates"`.
_FALLBACK_MODELS = ("claude-fable-5", "claude-mythos-5", "claude-opus-5", "claude-sonnet-5-5")
_UPDATES_MODELS = ("claude-fable-5", "claude-mythos-5", "claude-opus-5-5", "claude-sonnet-5-5")


def _as_dict(obj: Any) -> dict:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump(exclude_none=True)
    return dict(obj)


def _xy(v) -> tuple[Optional[float], Optional[float]]:
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return float(v[0]), float(v[1])
    return None, None


def _mods(text: Optional[str]) -> list[str]:
    if not text:
        return []
    try:
        mods, key = parse_combo(text)
    except KeyParseError:
        return []
    return mods


def member_to_action(name: str, inp: dict) -> Action:
    """Translate one computer-toolset member call into an Action."""
    x, y = _xy(inp.get("coordinate"))
    mods = _mods(inp.get("text")) if name not in ("key", "hold_key", "type") else []
    if name in ("left_click", "right_click", "middle_click"):
        return Action("click", x, y, button=name.split("_")[0], modifiers=mods)
    if name in ("double_click", "triple_click"):
        return Action(name, x, y, modifiers=mods)
    if name == "mouse_move":
        return Action("move", x, y)
    if name == "left_mouse_down":
        return Action("mouse_down", button="left")
    if name == "left_mouse_up":
        return Action("mouse_up", button="left")
    if name == "left_click_drag":
        sx, sy = _xy(inp.get("start_coordinate"))
        if sx is None or x is None:
            raise ValueError("left_click_drag needs start_coordinate and coordinate")
        return Action("drag", path=[(sx, sy), (x, y)], modifiers=mods)
    if name == "scroll":
        amount = int(inp.get("scroll_amount") or 3)
        direction = inp.get("scroll_direction", "down")
        sxv = {"left": -amount, "right": amount}.get(direction, 0)
        syv = {"up": -amount, "down": amount}.get(direction, 0)
        return Action("scroll", x, y, scroll_x=sxv, scroll_y=syv, modifiers=mods)
    if name == "key":
        return Action("key", combo=str(inp.get("text", "")), repeat=int(inp.get("repeat") or 1))
    if name == "hold_key":
        return Action("hold_key", combo=str(inp.get("text", "")), duration=float(inp.get("duration") or 1))
    if name == "type":
        return Action("type", text=str(inp.get("text", "")))
    if name == "wait":
        return Action("wait", duration=float(inp.get("duration") or 1))
    if name == "screenshot":
        return Action("screenshot")
    if name == "zoom":
        region = inp.get("region")
        if not (isinstance(region, (list, tuple)) and len(region) == 4):
            raise ValueError("zoom needs region [x0, y0, x1, y1]")
        return Action("zoom", region=tuple(float(v) for v in region))  # type: ignore[arg-type]
    if name == "cursor_position":
        return Action("cursor_position")
    raise ValueError(f"unsupported computer tool member: {name}")


def _image_block(frame: Frame) -> dict:
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": frame.media_type, "data": frame.b64},
    }


class AnthropicBackend(Backend):
    name = "Claude"

    def __init__(self, model: str, system: str, api_key: Optional[str] = None, client=None,
                 confirm_tool: bool = True):
        if client is None:
            import anthropic

            # With no key, the SDK also picks up an `ant auth login` profile.
            client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self.client = client
        self.model = model
        self.system = system
        self.tools: list[dict] = [{"type": "computer_toolset_20260801"}]
        for name, (desc, schema) in ACTION_TOOLS.items():
            self.tools.append({
                "name": name,
                "description": desc,
                "input_schema": schema,
                "eager_input_streaming": True,
            })
        if confirm_tool:
            self.tools.append({
                "name": CONFIRM_TOOL_NAME,
                "description": CONFIRM_TOOL_DESCRIPTION,
                "input_schema": CONFIRM_TOOL_SCHEMA,
                "eager_input_streaming": True,
            })
        self.messages: list[dict] = []
        self._fast_ok = True
        self._fallbacks_ok = model.startswith(_FALLBACK_MODELS)
        self._updates_ok = model.startswith(_UPDATES_MODELS)
        self._stream = None
        self._toolset_ids: set[str] = set()
        self._member_names: dict[str, str] = {}
        self._auto_image_ids: set[str] = set()
        # The session attaches a fresh screenshot to the last action result of a
        # batch, which saves a round trip per step. Turned off if rejected.
        self.allows_images_in_action_results = True
        self.last_usage = None
        self._pinned: set[int] = set()  # id() of image/document blocks the user attached
        self._emitted = False  # a call of the current attempt was already handed to the session

    # -- conversation state --------------------------------------------------

    def reset(self) -> None:
        self.messages = []
        self._pinned = set()

    # -- keeping long tasks inside the context window --------------------------

    def _screenshot_slots(self) -> list[tuple[list, dict]]:
        """(containing list, block) for every screenshot image, oldest first."""
        out: list[tuple[list, dict]] = []
        for m in self.messages:
            if m["role"] != "user" or not isinstance(m["content"], list):
                continue
            for blk in m["content"]:
                if not isinstance(blk, dict):
                    continue
                if blk.get("type") == "image" and id(blk) not in self._pinned:
                    out.append((m["content"], blk))
                elif blk.get("type") == "tool_result" and isinstance(blk.get("content"), list):
                    out.extend((blk["content"], c) for c in blk["content"]
                               if isinstance(c, dict) and c.get("type") == "image")
        return out

    def prune_images(self, keep: int = KEEP_IMAGES) -> int:
        slots = self._screenshot_slots()
        old = slots[:-keep] if keep > 0 else slots
        for lst, blk in old:
            for i, x in enumerate(lst):
                if x is blk:
                    lst[i] = {"type": "text", "text": REMOVED_IMAGE}
                    break
        return len(old)

    def _maybe_prune(self) -> None:
        if len(self._screenshot_slots()) > KEEP_IMAGES + PRUNE_SLACK:
            self.prune_images(KEEP_IMAGES)

    def drop_old_turns(self, keep_turns: int = KEEP_RECENT_TURNS) -> bool:
        """Remove the oldest (assistant, user) step pairs after the first request."""
        pairs = (len(self.messages) - 1) // 2
        drop = pairs - keep_turns
        if drop <= 0:
            return False
        del self.messages[1:1 + 2 * drop]
        first = self.messages[0]
        if isinstance(first["content"], list):
            first["content"] = list(first["content"]) + [
                {"type": "text", "text": "[Some earlier steps of this task were removed to save space.]"}]
        return True

    def _shrink_for(self, err: Exception) -> bool:
        msg = str(err).lower()
        if not ("too long" in msg or "too many tokens" in msg or "context" in msg and "exceed" in msg):
            return False
        return bool(self.prune_images(1)) or self.drop_old_turns()

    def _append_user_blocks(self, blocks: list[dict]) -> None:
        if self.messages and self.messages[-1]["role"] == "user":
            content = self.messages[-1]["content"]
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            self.messages[-1]["content"] = list(content) + blocks
        else:
            self.messages.append({"role": "user", "content": blocks})

    def add_user_message(self, text: str, frame: Optional[Frame], note: str = "") -> None:
        blocks: list[dict] = []
        if frame is not None:
            blocks.append(_image_block(frame))
        body = text if not note else f"{note}\n\n{text}"
        blocks.append({"type": "text", "text": body})
        self._append_user_blocks(blocks)

    def add_interruption(self, user_text: str) -> None:
        self._append_user_blocks([{"type": "text", "text": f"[Live correction from the user] {user_text}"}])

    def add_note(self, text: str) -> None:
        self._append_user_blocks([{"type": "text", "text": text}])

    def add_files(self, files: list, first_index: int = 1) -> None:
        from ..attachments import summary, text_block

        if not files:
            return
        blocks: list[dict] = [{"type": "text", "text": summary(files, first_index)}]
        for a in files:
            if a.kind == "image":
                blk = {"type": "image", "source": {"type": "base64", "media_type": a.media_type, "data": a.b64}}
                self._pinned.add(id(blk))  # never pruned like screenshots
                blocks.append(blk)
            elif a.kind == "pdf":
                blocks.append({"type": "document", "title": a.name,
                               "source": {"type": "base64", "media_type": "application/pdf", "data": a.b64}})
            elif a.kind == "text":
                blocks.append({"type": "text", "text": text_block(a)})
        self._append_user_blocks(blocks)

    def add_results(self, results: list[CallResult], user_text: Optional[str]) -> None:
        blocks: list[dict] = []
        self._auto_image_ids = set()
        for r in results:
            content: list[dict] = [{"type": "text", "text": r.text or ("OK" if r.ok else "Failed")}]
            block = {"type": "tool_result", "tool_use_id": r.call_id, "content": content}
            for t, mframe in getattr(r, "moments", []) or []:
                content.append({"type": "text", "text": f"[During the actions, +{t:.1f}s (small preview):]"})
                content.append(_image_block(mframe))
            if r.frame is not None:
                if getattr(r, "moments", None):
                    content.append({"type": "text", "text": "[The screen now; act on this one:]"})
                content.append(_image_block(r.frame))
                if self._member_names.get(r.call_id) not in ("screenshot", "zoom"):
                    self._auto_image_ids.add(r.call_id)
            if not r.ok:
                block["is_error"] = True
            if r.call_id in self._toolset_ids:
                block["toolset_name"] = "computer"
            blocks.append(block)
        if user_text:
            blocks.append({"type": "text", "text": f"[Live correction from the user] {user_text}"})
        self.messages.append({"role": "user", "content": blocks})

    # -- model call ----------------------------------------------------------

    def abort(self) -> None:
        """Close the in-flight stream from another thread."""
        s = self._stream
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    def _request(self, speed: SpeedProfile) -> dict:
        thinking: dict = {"type": "adaptive"}
        betas: list[str] = []
        if self._updates_ok:
            thinking["display"] = "updates"
            betas.append(BETA_THINKING_UPDATES)
        kw: dict = dict(
            model=self.model,
            max_tokens=32000,
            system=self.system,
            tools=self.tools,
            messages=self.messages,
            thinking=thinking,
            output_config={"effort": speed.effort},
            cache_control={"type": "ephemeral"},
        )
        if self._fallbacks_ok:
            betas.append(BETA_FALLBACK)
            kw["fallbacks"] = "default"
        if speed.fast_mode and self._fast_ok:
            kw["speed"] = "fast"
        if betas:
            kw["betas"] = betas
        return kw

    def _strip_action_result_images(self) -> bool:
        """Remove images we attached to non-screenshot results in the last
        (not yet answered) user message."""
        if not self.messages or self.messages[-1]["role"] != "user":
            return False
        changed = False
        for block in self.messages[-1]["content"]:
            if (isinstance(block, dict) and block.get("type") == "tool_result"
                    and block.get("tool_use_id") in self._auto_image_ids):
                block["content"] = [c for c in block["content"] if c.get("type") != "image"]
                changed = True
        self._auto_image_ids.clear()
        return changed

    def _disable_feature_for(self, err: Exception) -> bool:
        """Turn off an optional feature the API rejected. True if we can retry."""
        msg = str(err).lower()
        if self.allows_images_in_action_results and "image" in msg and self._strip_action_result_images():
            self.allows_images_in_action_results = False
            return True
        if self._fast_ok and ("speed" in msg or "fast" in msg):
            self._fast_ok = False
            return True
        if self._fallbacks_ok and "fallback" in msg:
            self._fallbacks_ok = False
            return True
        if self._updates_ok and ("display" in msg or "updates" in msg):
            self._updates_ok = False
            return True
        return False

    def step(self, speed: SpeedProfile, cancel: threading.Event, cb: StreamCallbacks) -> StepResult:
        import anthropic

        fixes = transient = 0
        while True:
            self._emitted = False
            self._maybe_prune()
            try:
                return self._step_once(speed, cancel, cb)
            except anthropic.AuthenticationError:
                return StepResult([], "", error="Claude API key missing or invalid. Open Settings to add one.")
            except TypeError as e:  # the SDK found no key at all ("Could not resolve authentication method")
                if "authentication" not in str(e):
                    raise
                return StepResult([], "", error="Claude API key missing. Open Settings to add one.")
            except (anthropic.BadRequestError, anthropic.PermissionDeniedError) as e:
                fixes += 1
                if fixes <= 6 and (self._shrink_for(e) or self._disable_feature_for(e)):
                    continue
                return StepResult([], "", error=f"The request was rejected: {e.message}")
            except anthropic.APIStatusError as e:
                if e.status_code == 429 and speed.fast_mode and self._fast_ok:
                    self._fast_ok = False  # fast mode has its own, smaller rate limit
                    continue
                if e.status_code not in TRANSIENT_STATUS:
                    return StepResult([], "", error=f"Claude API error {e.status_code}: {e.message}")
                reason = "Claude is busy" if e.status_code in (429, 529) else f"Claude error {e.status_code}"
            except anthropic.APIError as e:  # connection drops, errors inside the stream
                if cancel.is_set():
                    return StepResult([], "", cancelled=True)
                reason = f"Connection problem ({type(e).__name__})"
            except Exception:  # stream closed by abort()
                if cancel.is_set():
                    return StepResult([], "", cancelled=True)
                raise
            if cancel.is_set():
                return StepResult([], "", cancelled=True)
            if self._emitted:  # part of the turn already ran: the session reports it, then asks again
                return StepResult([], "", error=reason, retryable=True)
            if transient >= 10:
                return StepResult([], "", error=f"{reason}. Tried for several minutes; please try again later.")
            if not wait_before_retry(transient, cancel, cb, reason):
                return StepResult([], "", cancelled=True)
            transient += 1

    def _step_once(self, speed: SpeedProfile, cancel: threading.Event, cb: StreamCallbacks) -> StepResult:
        cancelled = False
        self._toolset_ids = set()
        self._member_names = {}
        t0 = time.perf_counter()
        first: Optional[float] = None
        with self.client.beta.messages.stream(**self._request(speed)) as stream:
            self._stream = stream
            try:
                for event in stream:
                    if first is None:
                        first = time.perf_counter() - t0
                    if cancel.is_set():
                        cancelled = True
                        break
                    et = getattr(event, "type", None)
                    if et == "thinking" and event.thinking:
                        cb.on_note(event.thinking)
                    elif et == "text" and event.text:
                        cb.on_text(event.text)
                    elif et == "content_block_stop" and cb.on_call is not None:
                        block = getattr(event, "content_block", None)
                        if getattr(block, "type", None) == "tool_use":
                            self._emitted = True
                            cb.on_call(self._block_to_call(block))
                if cancelled or cancel.is_set():
                    return StepResult([], "", cancelled=True)
                msg = stream.get_final_message()
            finally:
                self._stream = None
        self.last_usage = getattr(msg, "usage", None)
        result = self._parse(msg)
        result.first_event_s = first
        result.model_s = time.perf_counter() - t0
        u = self.last_usage
        if u is not None:
            result.input_tokens = (getattr(u, "input_tokens", 0) or 0) + (
                getattr(u, "cache_read_input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
            result.output_tokens = getattr(u, "output_tokens", None)
        return result

    def _block_to_call(self, block) -> ToolCall:
        """One complete tool_use block -> ToolCall (also used mid-stream)."""
        inp = _as_dict(block.input)
        if getattr(block, "toolset_name", None) == "computer":
            self._toolset_ids.add(block.id)
            self._member_names[block.id] = block.name
            try:
                return ToolCall(block.id, "computer", [member_to_action(block.name, inp)])
            except (ValueError, TypeError) as e:
                return ToolCall(block.id, "computer", error=str(e))
        if block.name in ACTION_TOOLS:
            try:
                return ToolCall(block.id, "action", [custom_tool_to_action(block.name, inp)])
            except (ValueError, TypeError, AttributeError) as e:
                return ToolCall(block.id, "action", error=str(e))
        if block.name == CONFIRM_TOOL_NAME:
            summary = inp.get("summary")
            if not isinstance(summary, str) or not summary.strip():
                return ToolCall(block.id, "confirm", error="summary must be a non-empty string")
            return ToolCall(block.id, "confirm", summary=summary.strip())
        return ToolCall(block.id, "unknown", error=f"Unknown tool {block.name}")

    def _parse(self, msg) -> StepResult:
        # Pass the content back unchanged (thinking blocks included).
        self.messages.append({"role": "assistant", "content": msg.content})
        if msg.stop_reason == "refusal":
            # The refused turn cannot be continued; drop it so the user can rephrase.
            self.messages.pop()
            return StepResult([], "", refused=True)

        calls: list[ToolCall] = []
        texts: list[str] = []
        for block in msg.content:
            btype = getattr(block, "type", None)
            if btype == "text":
                texts.append(block.text)
            elif btype == "tool_use":
                calls.append(self._block_to_call(block))
        text = "".join(texts).strip()
        if msg.stop_reason == "max_tokens" and not calls:
            text = text or "(The reply was cut off.)"
        return StepResult(calls, text)
