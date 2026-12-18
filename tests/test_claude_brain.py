"""The command bar's Claude Code brain, with a stand-in for the claude program."""

import sys
import textwrap
import threading
import time

import pytest

from freefall import claude_brain

FAKE = textwrap.dedent('''
    import json, sys
    print(json.dumps({"type": "system", "subtype": "init", "session_id": "s-1"}), flush=True)
    for line in sys.stdin:
        msg = json.loads(line)
        text = msg["message"]["content"][0]["text"]
        print(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "ToolSearch", "input": {}},
            {"type": "tool_use", "name": "mcp__freefall__click", "input": {"target": "Send"}}]}}), flush=True)
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                          "result": "done: " + text, "session_id": "s-1"}), flush=True)
''')


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE)
    runner = tmp_path / ("claude.bat" if sys.platform == "win32" else "claude")
    if sys.platform == "win32":
        runner.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        runner.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        runner.chmod(0o755)
    monkeypatch.setattr(claude_brain, "claude_path", lambda: str(runner))
    return runner


def test_requests_go_to_claude_code_and_steps_and_replies_come_back(fake_claude):
    steps, replies, errors = [], [], []
    got = threading.Event()
    brain = claude_brain.ClaudeBrain(on_step=lambda n, a: steps.append((n, a)),
                                     on_reply=lambda t: (replies.append(t), got.set()),
                                     on_error=lambda e: (errors.append(e), got.set()), mcp_command=["freefall-mcp"])
    try:
        brain.submit("send it")
        assert got.wait(15), "no reply"
        assert replies == ["done: send it"] and not errors
        assert steps == [("mcp__freefall__click", {"target": "Send"})]  # Claude Code's own tools are not shown
        assert brain.session_id == "s-1" and not brain.busy
        got.clear()
        brain.submit("again")  # the same process, the same conversation
        assert got.wait(15) and replies[-1] == "done: again"
    finally:
        brain.close()


def test_stop_ends_the_request_and_the_next_one_resumes_the_conversation(fake_claude):
    brain = claude_brain.ClaudeBrain(on_step=lambda n, a: None, on_reply=lambda t: None, on_error=lambda e: None,
                                     mcp_command=["freefall-mcp"])
    brain.session_id = "s-1"
    cmd = brain._command()
    assert "--resume" in cmd and "s-1" in cmd and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--allowedTools") + 1] == "mcp__freefall"  # only FreeFall's tools
    brain.submit("x")
    time.sleep(0.5)
    brain.stop()
    assert brain.proc is None and not brain.busy


def test_step_labels():
    from freefall.ui import strings

    strings.set_language("en")
    tr, q = strings.tr, strings.quoted
    assert claude_brain.describe_tool("mcp__freefall__click", {"target": "Send"}, tr, q) == "Clicking “Send”"
    assert claude_brain.describe_tool("mcp__freefall__read", {}, tr, q) == "Reading the screen"
    assert claude_brain.describe_tool("mcp__freefall__open", {"target": "notepad"}, tr, q) == "Opening “notepad”"


def test_a_correction_goes_into_the_running_request(fake_claude):
    replies = []
    got = threading.Event()
    brain = claude_brain.ClaudeBrain(on_step=lambda n, a: None,
                                     on_reply=lambda t: (replies.append(t), got.set() if len(replies) == 2 else None),
                                     on_error=lambda e: None, mcp_command=["freefall-mcp"], model="claude-sonnet-5-5")
    try:
        brain.submit("send it")
        pid = brain.proc.pid
        brain.correct("no, the other one")
        assert got.wait(15)
        assert brain.proc.pid == pid  # the same Claude Code: nothing restarted
        assert replies[1] == "done: The user, while you work: no, the other one"
        cmd = brain._command()
        assert cmd[cmd.index("--model") + 1] == "claude-sonnet-5-5"
        assert cmd[cmd.index("--setting-sources") + 1] == "project,local"  # the user's hooks stay out
    finally:
        brain.close()


def test_spoken_request_starts_on_the_first_words():
    """With Claude Code the bar does not wait for the end of the sentence: the first words
    start the work, the growing sentence follows, then the whole request."""
    from types import SimpleNamespace

    pytest.importorskip("PySide6")
    from freefall.app import Controller
    from freefall.claude_brain import LIVE_DONE, LIVE_MORE, LIVE_START

    sent = []
    brain = SimpleNamespace(busy=True, correct=lambda t, prefix="": sent.append(("more", t)))
    f = SimpleNamespace(_live_text="", _live_at=0.0, _live_seen=0.0, LIVE_MIN_WORDS=3, LIVE_EVERY_S=0.0,
                        _needs_key=lambda: False, glow=SimpleNamespace(clear_marks=lambda: None),
                        _give_focus_back=lambda: None, brain=None,
                        _cc_submit=lambda t: sent.append(("start", t)), _claude=lambda: brain)
    Controller._live_partial(f, "open")  # too few words yet
    assert sent == []
    Controller._live_partial(f, "open youtube and")
    Controller._live_partial(f, "open youtube and play pink floyd")
    assert sent == [("start", LIVE_START + "open youtube and"),
                    ("more", LIVE_MORE + "open youtube and play pink floyd")]
    assert f._live_text and LIVE_DONE
