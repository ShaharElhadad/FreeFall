"""Connecting FreeFall to an agent: one line for Claude Code, Codex or an agent the user builds."""

import json
import os

import pytest

from freefall import mcp_setup

CMD = ["/opt/FreeFall/freefall-mcp"]


def test_one_line_per_agent():
    lines = mcp_setup.commands(CMD)
    assert lines["claude"].startswith("claude mcp add --scope user freefall -- ")
    assert lines["codex"].startswith("codex mcp add freefall -- ")
    assert CMD[0] in lines["claude"] and CMD[0] in lines["codex"]
    # for an agent being built: the coding agent runs `freefall-mcp prompt` for the details
    assert "freefall-mcp prompt" in lines["agent"]


def test_prompt_tells_a_coding_agent_how_to_wire_it():
    text = mcp_setup.agent_prompt(CMD)
    for part in ("stdio", "mcpServers", "Claude Agent SDK", "OpenAI Agents SDK", "screenshot", "Esc", CMD[0]):
        assert part in text
    snippet = json.loads(mcp_setup.config_snippet(CMD))
    assert snippet == {"mcpServers": {"freefall": {"command": CMD[0], "args": []}}}


def test_freefall_mcp_prompt_prints_it(capsys):
    from freefall.mcp_server import main

    assert main(["prompt"]) == 0
    assert "Connect FreeFall to the AI agent in this project" in capsys.readouterr().out


def test_status_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_setup, "_home", lambda: tmp_path)
    monkeypatch.setattr(mcp_setup, "_appdata", lambda: tmp_path / "AppData")
    monkeypatch.setattr(mcp_setup.shutil, "which", lambda _n: None)
    (tmp_path / ".cursor").mkdir()
    (tmp_path / ".cursor" / "mcp.json").write_text(json.dumps({"mcpServers": {"freefall": {}}}))
    (tmp_path / ".codex").mkdir()
    got = {r.client: r.status for r in mcp_setup.status()}
    assert got["Cursor"] == "already" and got["Codex"] == "available" and got["Claude Code"] == "missing"
    assert not (tmp_path / ".codex" / "config.toml").exists()


@pytest.fixture
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_onboarding_step_two_is_one_line_to_copy(qapp, monkeypatch):
    monkeypatch.setattr(mcp_setup, "server_command", lambda: CMD)
    from freefall.config import Settings
    from freefall.ui.onboarding import Onboarding

    ob = Onboarding(Settings())
    ob._goto(1)
    assert ob.connect_line.text() == mcp_setup.commands(CMD)["claude"]
    ob._connect_target_changed("agent")
    assert "prompt" in ob.connect_line.text()
    ob.copy_btn.click()
    from PySide6.QtWidgets import QApplication

    assert QApplication.clipboard().text() == mcp_setup.commands(CMD)["agent"]
    # the built-in agent and its key are optional and folded away
    assert ob.builtin_box.isHidden() == (not ob.builtin_toggle.isChecked())
    # the panel is painted fully opaque
    assert ob.panel.color().alpha() == 255
    ob.close()
