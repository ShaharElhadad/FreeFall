"""Claude Code as the brain of FreeFall's own command bar: no API key of FreeFall's.

When the user speaks or types to FreeFall, the request goes to Claude Code on this
computer (the user's own subscription), which uses FreeFall's MCP tools to act. Claude
Code is kept running between requests (streaming JSON in and out), so each request
starts at once and the conversation continues.

The MCP server it starts shows the glowing border, the agent's pointer and the label at
the top of the screen, exactly as when the user works in Claude Code itself.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable, Optional

# Speech goes to Claude Code while the user is still speaking (the work starts on the first words)
LIVE_START = "(The user is still speaking; so far:) "
LIVE_MORE = "(The user is still speaking; so far:) "
LIVE_DONE = "(The user finished speaking. The whole request:) "

FRESH_AFTER_S = 20 * 60  # a request after this long idle starts a new conversation (fast, and no old context)

PROMPT = """You are the brain of FreeFall's command bar: the user speaks or types to you on their own \
computer, and you do it with the freefall tools (they see the screen and act on it).
- Speech reaches you live, while the user is still speaking: "(The user is still speaking; so far:) ..." \
and then "(The user finished speaking. The whole request:) ...". Start at once on what is already clear \
(open the app or the site, search) and follow the latest words as they come. Don't send, buy, delete or \
type the final wording of a message until the user finished speaking. Speech recognition can mishear: \
read the words for their meaning.
- Act; don't explain what you will do. Read the screen as text (read) before acting; act on controls by \
their names (click target=, type_text into=); take a screenshot only when text is not enough.
- When the user asks for a drawing, draw it with the mouse (draw_shape / draw_path) so they watch it being drawn; do not paste ready-made shapes (such as Excalidraw JSON) unless the user asks to paste or insert them.
- Charts and canvases (TradingView, maps, editors) have no text to read: take a screenshot, zoom in on the part you need, pick the app's own tool (e.g. its trend line tool) and drag from point to point.
- Use the browser the user already has open (navigate opens your page in a new tab there); never start \
another browser window.
- Keys and text go to the active window: look first, and get to the right window with focus_window or \
navigate; never press ctrl+l or ctrl+t to browse, use navigate.
- Finish the whole task by yourself. If a step fails, try another way. When only the user can go on (sign \
in, a password, a captcha, a code), call wait_for_user with what they should do; when it returns, carry on.
- Check the result matches the request before you finish (e.g. the video playing is by the artist the \
user named: search for it, don't pick something from a home page).
- Before sending, buying, deleting, posting or changing settings, ask the user first, unless they clearly \
asked for exactly that (e.g. "send Tamir an email saying ...").
- When done, answer in one or two short sentences, in the language the user wrote in (Hebrew if they \
wrote Hebrew). No markdown."""


def claude_path() -> Optional[str]:
    """The Claude Code program, or None if it is not installed."""
    found = shutil.which("claude")
    if found:
        return found
    home = os.path.expanduser("~")
    for p in (os.path.join(home, ".local", "bin", "claude"), os.path.join(home, ".claude", "local", "claude"),
              os.path.join(home, ".local", "bin", "claude.exe")):
        if os.path.exists(p):
            return p
    return None


def available() -> bool:
    return claude_path() is not None


def describe_tool(name: str, args: dict, tr: Callable[..., str], quoted: Callable[[str], str]) -> str:
    """A step label for the bar from one of FreeFall's tool calls."""
    tool = name.rsplit("__", 1)[-1]
    target = str(args.get("target") or args.get("into") or "")
    text = str(args.get("text") or "")
    short = text if len(text) <= 32 else text[:31] + "…"
    if tool == "click" and target:
        return tr("desc.el.clicking").format(quoted=quoted(target))
    if tool == "type_text":
        return tr("desc.type").format(quoted=quoted(short), n=len(text), combo="")
    if tool == "focus_window":
        return tr("cc.switching", quoted=quoted(str(args.get("title", ""))))
    if tool in ("read", "read_page", "ui_elements", "list_windows"):
        return tr("cc.reading")
    if tool in ("screenshot", "zoom"):
        return tr("cc.looking")
    if tool == "open":
        return tr("cc.opening", quoted=quoted(str(args.get("target", ""))))
    if tool == "wait_for_user":
        return str(args.get("message", "")) or tr("cc.working")
    if tool == "press":
        return tr("desc.key").format(combo=str(args.get("keys", "")), quoted="", n=0)
    return tr("cc.working")


class ClaudeBrain:
    """One Claude Code process, kept running; requests go in, events come out (any thread)."""

    def __init__(self, on_step: Callable[[str, dict], None], on_reply: Callable[[str], None],
                 on_error: Callable[[str], None], mcp_command: Optional[list[str]] = None,
                 model: str = ""):
        self.on_step, self.on_reply, self.on_error = on_step, on_reply, on_error
        self.mcp_command = mcp_command
        self.model = model  # "" = the model the user chose in Claude Code
        self.effort = "medium"  # quick to start acting; the bar is a conversation, not a long job
        self.proc: Optional[subprocess.Popen] = None
        self.session_id: Optional[str] = None
        self.busy = False
        self._lock = threading.Lock()
        self._stopping = False
        self._finished_at = 0.0

    # -- process --------------------------------------------------------------

    def _command(self) -> list[str]:
        from .mcp_setup import server_command

        claude = claude_path()
        if claude is None:
            raise RuntimeError("Claude Code is not installed")
        cmd = self.mcp_command or server_command()
        # the command bar shows the steps itself; the server keeps the border and the pointer
        mcp = json.dumps({"mcpServers": {"freefall": {"command": cmd[0], "args": cmd[1:],
                                                      "env": {"FREEFALL_TOP_LABEL": "0"}}}})
        args = [claude, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--mcp-config", mcp, "--strict-mcp-config", "--allowedTools", "mcp__freefall",
                # the user's own hooks and plugins stay out: they added steps (and seconds) to every request
                "--setting-sources", "project,local",
                "--append-system-prompt", PROMPT]
        if self.effort:
            args += ["--effort", self.effort]
        if self.model:
            args += ["--model", self.model]
        if self.session_id:
            args += ["--resume", self.session_id]  # after a stop: the same conversation
        if claude.lower().endswith((".cmd", ".bat")):
            args = ["cmd", "/c", *args]
        return args

    def _start(self) -> None:
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        # FreeFall's tools load at the start (not searched for on the first request): one step fewer
        env = dict(os.environ, ENABLE_TOOL_SEARCH="false")
        self.proc = subprocess.Popen(self._command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1,
                                     creationflags=flags, cwd=os.path.expanduser("~"), env=env)
        proc = self.proc
        threading.Thread(target=self._read, args=(proc,), name="freefall-claude-out", daemon=True).start()
        threading.Thread(target=self._drain, args=(proc,), name="freefall-claude-err", daemon=True).start()

    def warm_up(self) -> None:
        """Start Claude Code ahead of the first request (it takes a few seconds)."""
        with self._lock:
            if self.proc is None or self.proc.poll() is not None:
                try:
                    self._start()
                except Exception as e:
                    self.on_error(str(e))

    # -- requests -------------------------------------------------------------

    def submit(self, text: str) -> None:
        if not self.busy and self._finished_at and time.monotonic() - self._finished_at > FRESH_AFTER_S:
            self.new_conversation()  # a new request after a long break: a fresh conversation
        with self._lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self.busy = True
            self._stopping = False
            msg = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}
            try:
                self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except OSError as e:
                self.busy = False
                self.on_error(f"Claude Code stopped: {e}")

    def correct(self, text: str, prefix: str = "The user, while you work: ") -> None:
        """Something the user said while Claude Code works: it goes into the running request
        (taken at its next step), not a new one, so nothing restarts."""
        with self._lock:
            if self.proc is None or self.proc.poll() is not None or not self.busy:
                pass
            else:
                msg = {"type": "user", "message": {"role": "user", "content": [
                    {"type": "text", "text": prefix + text}]}}
                try:
                    self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                    self.proc.stdin.flush()
                    return
                except OSError:
                    pass
        self.submit(text)

    def stop(self) -> None:
        """Stop the current request now. The conversation continues with the next one."""
        with self._lock:
            proc, self.proc = self.proc, None
            self._stopping = True
            self.busy = False
        if proc is not None and proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                               creationflags=0x08000000)
            else:
                proc.terminate()

    def new_conversation(self) -> None:
        self.stop()
        self.session_id = None
        self._finished_at = 0.0

    def close(self) -> None:
        self.stop()

    # -- output ---------------------------------------------------------------

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get("type")
            if ev.get("session_id"):
                self.session_id = ev["session_id"]
            if kind == "assistant":
                for block in (ev.get("message") or {}).get("content") or []:
                    if block.get("type") == "tool_use" and "freefall" in block.get("name", ""):
                        self.on_step(block.get("name", ""), block.get("input") or {})  # FreeFall's tools only
            elif kind == "result":
                self.busy = False
                self._finished_at = time.monotonic()
                text = (ev.get("result") or "").strip()
                if ev.get("is_error") and not text:
                    text = "Claude Code could not finish this request."
                (self.on_error if ev.get("is_error") else self.on_reply)(text)
        if proc is self.proc and not self._stopping and self.busy:
            self.busy = False
            self.on_error("Claude Code stopped unexpectedly.")

    @staticmethod
    def _drain(proc: subprocess.Popen) -> None:
        assert proc.stderr is not None
        for _ in proc.stderr:
            pass
