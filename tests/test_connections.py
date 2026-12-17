"""Which agents connected to FreeFall: recorded by the MCP server, shown in the app."""

import asyncio
import os
import sys
import time

import pytest

from freefall import connections
from freefall.mcp_setup import Result


@pytest.fixture(autouse=True)
def tmp_app_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(connections, "app_dir", lambda: tmp_path)
    return tmp_path


def test_known_agents_get_their_names_and_custom_ones_keep_theirs():
    assert connections.display_name("claude-code") == "Claude Code"
    assert connections.display_name("codex-mcp-client") == "Codex"
    assert connections.display_name("", "cursor.exe") == "Cursor"
    assert connections.display_name("my-sales-agent") == "my-sales-agent"
    assert connections.is_known("Claude Code") and not connections.is_known("my-sales-agent")


def test_record_and_overview():
    now = time.time()
    connections.record("claude-code", "2.1", "claude.exe", now=now - 60)
    connections.record("my-sales-agent", "1.0", "python.exe", used=True, now=now - 3600)
    connections.record("my-sales-agent", "1.0", "python.exe", used=True, now=now - 30)
    rows = connections.overview([Result("Claude Code", "already"), Result("Codex", "available"),
                                 Result("Cursor", "missing")])
    by = {r["name"]: r for r in rows}
    assert set(by) == {"Claude Code", "my-sales-agent", "Codex"}  # Cursor is not installed
    assert by["my-sales-agent"]["custom"] and by["my-sales-agent"]["connected"] and by["my-sales-agent"]["calls"] == 2
    assert by["Codex"]["installed"] and not by["Codex"]["connected"]
    assert rows[-1]["name"] == "Codex"  # connected ones first
    assert connections.ago(now - 30, now) == ("now", 0) and connections.ago(now - 7200, now) == ("hours", 2)


def test_the_mcp_server_records_the_agent_that_connects(tmp_path):
    from mcp import StdioServerParameters
    from mcp.client import Client
    from mcp.types import Implementation

    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path), APPDATA=str(tmp_path), HF_HUB_OFFLINE="1")
    params = StdioServerParameters(command=sys.executable, args=["-m", "freefall", "mcp", "--no-ui"], env=env)

    async def go():
        async with Client(params, client_info=Implementation(name="my-sales-agent", version="1.0")) as c:
            await c.call_tool("list_windows", {})

    asyncio.run(go())
    import json

    data = json.loads((tmp_path / "Freefall" / "connections.json").read_text(encoding="utf-8"))
    e = data["my-sales-agent"]
    assert e["version"] == "1.0" and e["calls"] == 1 and e["program"]
