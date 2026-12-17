"""Which AI agents have connected to FreeFall, including ones the user built.

The MCP server records every agent that connects (the name it gives in the MCP
handshake, and the program that started FreeFall) and when it last used a tool.
The app shows this list in Settings and on the setup screen.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from .config import app_dir

_LOCK = threading.Lock()

# Names agents give themselves in the MCP handshake -> the name people know
KNOWN = {
    "claude-code": "Claude Code", "claude code": "Claude Code", "claude-agent-sdk": "Claude Agent SDK",
    "claude-ai": "Claude Desktop", "claude desktop": "Claude Desktop", "claude": "Claude Desktop",
    "codex": "Codex", "codex-mcp-client": "Codex", "codex_cli_rs": "Codex",
    "cursor": "Cursor", "cursor-vscode": "Cursor", "visual studio code": "VS Code", "vscode": "VS Code",
    "windsurf": "Windsurf", "windsurf-client": "Windsurf", "gemini-cli": "Gemini CLI", "gemini-cli-mcp-client": "Gemini CLI",
    "antigravity": "Antigravity", "grok": "Grok Build", "grok-build": "Grok Build", "grok-cli": "Grok Build",
    "openai-agents": "OpenAI Agents SDK", "mcp": "MCP client",
}
# Programs that start FreeFall for these agents (when the handshake gives no name)
PROGRAMS = {"claude": "Claude Code", "claude.exe": "Claude Code", "codex": "Codex", "codex.exe": "Codex",
            "cursor": "Cursor", "cursor.exe": "Cursor", "code": "VS Code", "code.exe": "VS Code",
            "windsurf": "Windsurf", "windsurf.exe": "Windsurf", "antigravity": "Antigravity",
            "antigravity.exe": "Antigravity", "gemini": "Gemini CLI"}


def path() -> Path:
    return app_dir() / "connections.json"


def display_name(client: str, program: str = "") -> str:
    c = (client or "").strip()
    if c and c.lower() in KNOWN:
        return KNOWN[c.lower()]
    for key, name in KNOWN.items():  # "claude-code 2.1" and similar
        if c.lower().startswith(key + " ") or c.lower().startswith(key + "/"):
            return name
    if c:
        return c  # an agent the user built: the name it gives itself
    return PROGRAMS.get((program or "").lower(), program or "Unknown agent")


def is_known(name: str) -> bool:
    return name in set(KNOWN.values()) - {"MCP client"}


def parent_program(pid: Optional[int] = None) -> str:
    """The program that started this process (for a stdio server: the agent)."""
    pid = pid or os.getppid()
    try:
        if sys.platform == "win32":
            from .winutil import _process_name

            return _process_name(pid)
        if sys.platform.startswith("linux"):
            return os.path.basename(os.readlink(f"/proc/{pid}/exe")).lower()
        import subprocess

        out = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, timeout=3).stdout
        return os.path.basename(out.strip()).lower()
    except Exception:
        return ""


def _read() -> dict:
    try:
        return json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record(client: str, version: str = "", program: str = "", used: bool = False, now: Optional[float] = None) -> str:
    """Note that an agent connected (or used a tool). Returns its display name."""
    name = display_name(client, program)
    now = now or time.time()
    with _LOCK:
        data = _read()
        e = data.get(name.lower()) or {"name": name, "first_seen": now, "calls": 0}
        e.update(name=name, client=client or e.get("client", ""), version=version or e.get("version", ""),
                 program=program or e.get("program", ""), last_seen=now)
        if used:
            e["last_used"] = now
            e["calls"] = int(e.get("calls", 0)) + 1
        data[name.lower()] = e
        try:
            tmp = path().with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path())
        except OSError:
            pass
    return name


def load() -> list[dict]:
    """Every agent seen, most recent first."""
    return sorted(_read().values(), key=lambda e: -float(e.get("last_seen", 0)))


def forget(name: str) -> None:
    with _LOCK:
        data = _read()
        data.pop(name.lower(), None)
        try:
            path().write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def ago(ts: float, now: Optional[float] = None) -> tuple[str, int]:
    """("now"|"minutes"|"hours"|"days", n) for showing when an agent was last active."""
    s = max(0, (now or time.time()) - float(ts))
    if s < 90:
        return "now", 0
    if s < 3600:
        return "minutes", int(s // 60)
    if s < 86400:
        return "hours", int(s // 3600)
    return "days", int(s // 86400)


class Recorder:
    """MCP server middleware: records the agent on connect and on tool use (at most every 20 s)."""

    def __init__(self, on_client=None):
        self.program = parent_program()
        self.on_client = on_client  # told the agent's display name once it says who it is
        self._last = 0.0
        self._client = ("", "")

    async def __call__(self, ctx, call_next):
        result = await call_next(ctx)
        try:
            if ctx.method == "initialize":
                info = (ctx.params or {}).get("clientInfo") or {}
                self._client = (str(info.get("name", "")), str(info.get("version", "")))
                if self.on_client:
                    self.on_client(display_name(self._client[0], self.program))
                self._save(used=False)
            elif ctx.method == "tools/call" and time.monotonic() - self._last > 20:
                if not self._client[0]:
                    cp = getattr(ctx.session, "client_params", None)
                    info = getattr(cp, "client_info", None) or getattr(cp, "clientInfo", None)
                    if info is not None:
                        self._client = (str(getattr(info, "name", "")), str(getattr(info, "version", "")))
                self._save(used=True)
        except Exception:
            pass
        return result

    def _save(self, used: bool) -> None:
        self._last = time.monotonic()
        threading.Thread(target=record, args=(*self._client, self.program, used), daemon=True).start()


def overview(status: list, now: Optional[float] = None) -> list[dict]:
    """One row per agent for the app: the agents installed here (from their settings) and
    every agent that has connected, including ones the user built.

    Each row: name, connected (set up or seen), installed, custom (built by the user),
    last_used (timestamp or None), calls."""
    rows: dict[str, dict] = {}
    for r in status or []:
        if r.status == "missing":
            continue
        rows[r.client.lower()] = {"name": r.client, "connected": r.status in ("already", "added"),
                                  "installed": True, "custom": False, "last_used": None, "calls": 0}
    for e in load():
        name = e.get("name") or "Unknown agent"
        row = rows.setdefault(name.lower(), {"name": name, "installed": False, "custom": not is_known(name),
                                             "last_used": None, "calls": 0})
        row.update(connected=True, last_used=e.get("last_used") or e.get("last_seen"), calls=int(e.get("calls", 0)),
                   program=e.get("program", ""))
    return sorted(rows.values(), key=lambda r: (not r["connected"], -(r["last_used"] or 0), r["name"].lower()))
