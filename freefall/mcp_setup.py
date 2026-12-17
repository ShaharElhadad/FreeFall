"""`freefall-mcp setup`: connect FreeFall to the AI agents installed on this computer.

Finds Claude Code, Codex, Claude Desktop, Cursor, VS Code, Windsurf and Gemini CLI, and adds
FreeFall to each one's MCP configuration. Existing settings are kept (a .bak copy is written
before a file is changed), and running it again changes nothing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

NAME = "freefall"


@dataclass
class Result:
    client: str
    status: str  # "added" | "already" | "missing" | "failed"
    detail: str = ""


def server_command() -> list[str]:
    """How an agent should start the FreeFall MCP server on this computer."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).with_name("freefall-mcp.exe")
        return [str(exe)]
    # From source (or pip): the same Python and code as this app, never an older installed copy
    py = Path(sys.executable)
    if py.name.lower() == "pythonw.exe" and py.with_name("python.exe").exists():
        py = py.with_name("python.exe")
    return [str(py), "-m", "freefall", "mcp"]


def _home() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home())


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or _home() / "AppData" / "Roaming")


def _merge_json(path: Path, key: str, entry: dict, create: bool = False) -> str:
    """Add `entry` under `key` -> NAME in a JSON config file. Returns added/already/missing."""
    if not path.exists():
        if not create:
            return "missing"
        data: dict = {}
    else:
        text = path.read_text(encoding="utf-8").strip()
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            raise RuntimeError(f"{path} is not valid JSON; left unchanged") from None
    servers = data.setdefault(key, {})
    if servers.get(NAME) == entry:
        return "already"
    if path.exists():
        shutil.copyfile(path, path.with_name(path.name + ".bak"))
    servers[NAME] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return "added"


def _stdio(cmd: list[str], vscode: bool = False) -> dict:
    entry = {"command": cmd[0], "args": cmd[1:]}
    return {"type": "stdio", **entry} if vscode else entry


def claude_code(cmd: list[str], run=subprocess.run) -> Result:
    claude = shutil.which("claude")
    if not claude:
        return Result("Claude Code", "missing")
    listed = run([claude, "mcp", "get", NAME], capture_output=True, text=True, timeout=60)
    if listed.returncode == 0:
        return Result("Claude Code", "already")
    r = run([claude, "mcp", "add", "--scope", "user", NAME, "--", *cmd], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return Result("Claude Code", "failed", (r.stderr or r.stdout).strip()[:200])
    return Result("Claude Code", "added")


def codex(cmd: list[str]) -> Result:
    folder = _home() / ".codex"
    if not folder.is_dir() and not shutil.which("codex"):
        return Result("Codex", "missing")
    path = folder / "config.toml"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if f"[mcp_servers.{NAME}]" in text:
        return Result("Codex", "already")
    if path.exists():
        shutil.copyfile(path, path.with_name(path.name + ".bak"))
    args = ", ".join(json.dumps(a) for a in cmd[1:])
    block = f'\n[mcp_servers.{NAME}]\ncommand = {json.dumps(cmd[0])}\nargs = [{args}]\n'
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip("\n") + ("\n" if text else "") + block, encoding="utf-8")
    return Result("Codex", "added")


def _json_client(name: str, folder: Path, file: str, key: str, cmd: list[str], vscode: bool = False) -> Result:
    if not folder.is_dir():
        return Result(name, "missing")
    try:
        status = _merge_json(folder / file, key, _stdio(cmd, vscode), create=True)
    except (RuntimeError, OSError) as e:
        return Result(name, "failed", str(e))
    return Result(name, status)


def clients(cmd: list[str]) -> list[Callable[[], Result]]:
    home, appdata = _home(), _appdata()
    return [
        lambda: claude_code(cmd),
        lambda: codex(cmd),
        lambda: _json_client("Claude Desktop", appdata / "Claude", "claude_desktop_config.json", "mcpServers", cmd),
        lambda: _json_client("Cursor", home / ".cursor", "mcp.json", "mcpServers", cmd),
        lambda: _json_client("VS Code", appdata / "Code" / "User", "mcp.json", "servers", cmd, vscode=True),
        lambda: _json_client("Windsurf", home / ".codeium" / "windsurf", "mcp_config.json", "mcpServers", cmd),
        lambda: _json_client("Gemini CLI", home / ".gemini", "settings.json", "mcpServers", cmd),
    ]


def status(run=subprocess.run) -> list[Result]:
    """Which agents are on this computer and whether FreeFall is connected to each,
    without changing anything: "already" (connected), "available" or "missing"."""
    home, appdata = _home(), _appdata()
    out: list[Result] = []
    claude = shutil.which("claude")
    if claude:
        try:
            got = run([claude, "mcp", "get", NAME], capture_output=True, text=True, timeout=30)
            out.append(Result("Claude Code", "already" if got.returncode == 0 else "available"))
        except Exception:
            out.append(Result("Claude Code", "available"))
    else:
        out.append(Result("Claude Code", "missing"))
    codex_cfg = home / ".codex" / "config.toml"
    if (home / ".codex").is_dir() or shutil.which("codex"):
        text = codex_cfg.read_text(encoding="utf-8") if codex_cfg.exists() else ""
        out.append(Result("Codex", "already" if f"[mcp_servers.{NAME}]" in text else "available"))
    else:
        out.append(Result("Codex", "missing"))
    for name, folder, file, key in (
        ("Claude Desktop", appdata / "Claude", "claude_desktop_config.json", "mcpServers"),
        ("Cursor", home / ".cursor", "mcp.json", "mcpServers"),
        ("VS Code", appdata / "Code" / "User", "mcp.json", "servers"),
        ("Windsurf", home / ".codeium" / "windsurf", "mcp_config.json", "mcpServers"),
        ("Gemini CLI", home / ".gemini", "settings.json", "mcpServers"),
    ):
        if not folder.is_dir():
            out.append(Result(name, "missing"))
            continue
        try:
            data = json.loads((folder / file).read_text(encoding="utf-8")) if (folder / file).exists() else {}
            connected = NAME in (data.get(key) or {})
        except (ValueError, OSError):
            connected = False
        out.append(Result(name, "already" if connected else "available"))
    return out


def config_snippet(cmd: Optional[list[str]] = None) -> str:
    """The JSON most MCP clients take, for connecting any agent by hand."""
    cmd = cmd or server_command()
    return json.dumps({"mcpServers": {NAME: {"command": cmd[0], "args": cmd[1:]}}}, indent=2)


def _shell(args: list[str]) -> str:
    if sys.platform == "win32":
        return subprocess.list2cmdline(args)
    import shlex

    return shlex.join(args)


def commands(cmd: Optional[list[str]] = None) -> dict[str, str]:
    """One line to connect FreeFall: a command for Claude Code and Codex, and a
    message to give any coding agent for an agent the user is building."""
    cmd = cmd or server_command()
    return {
        "claude": _shell(["claude", "mcp", "add", "--scope", "user", NAME, "--", *cmd]),
        "codex": _shell(["codex", "mcp", "add", NAME, "--", *cmd]),
        "agent": (f"Connect the FreeFall MCP server to the AI agent in this project. "
                  f"Run {_shell([*cmd, 'prompt'])} and follow what it prints."),
    }


def agent_prompt(cmd: Optional[list[str]] = None) -> str:
    """A message to paste into Claude Code, Codex or any coding agent, so it connects
    FreeFall to an agent the user is building in that project."""
    cmd = cmd or server_command()
    command, args = json.dumps(cmd[0]), json.dumps(cmd[1:])
    return f"""Connect FreeFall to the AI agent in this project, so the agent can see and control this computer.

FreeFall is a local MCP server that talks over stdio. It needs no API key: the agent does the thinking.
Start it with:
  command: {command}
  args: {args}

Wire it in the way that fits how the agent is built:
- MCP client config (mcpServers JSON):
{config_snippet(cmd)}
- Claude Agent SDK (Python): ClaudeAgentOptions(mcp_servers={{"freefall": {{"type": "stdio", "command": {command}, "args": {args}}}}}, allowed_tools=["mcp__freefall__*"])
- Claude Agent SDK (TypeScript): mcpServers: {{ freefall: {{ type: "stdio", command: {command}, args: {args} }} }}
- OpenAI Agents SDK (Python): MCPServerStdio(params={{"command": {command}, "args": {args}}}), passed in mcp_servers=[...]
- Any other framework: its MCP stdio client, with the same command and args.

The agent gets tools such as screenshot, read, read_page, click, type_text, press, scroll, open, list_windows,
focus_window and show_on_screen. Tell it in its instructions to look (screenshot or read) before it acts and
to check the result after. The user can stop it at any moment with Esc.

When it is wired, run the agent once with a small task, for example "open Notepad and type hello",
and tell me what you changed."""


def setup(cmd: Optional[list[str]] = None) -> list[Result]:
    cmd = cmd or server_command()
    out = []
    for fn in clients(cmd):
        try:
            out.append(fn())
        except Exception as e:  # one broken client never stops the others
            out.append(Result("?", "failed", str(e)))
    return out


def report(results: list[Result]) -> str:
    marks = {"added": "connected", "already": "already connected", "failed": "could not connect"}
    lines = [f"- {r.client}: {marks[r.status]}{' (' + r.detail + ')' if r.detail else ''}"
             for r in results if r.status != "missing"]
    if not lines:
        return ("No AI agents found on this computer (Claude Code, Codex, Claude Desktop, Cursor, VS Code, "
                "Windsurf, Gemini CLI). Install one, then run this again.")
    return "FreeFall and your AI agents:\n" + "\n".join(lines) + "\nRestart an agent for it to see FreeFall."


def main(argv: Optional[list[str]] = None) -> int:
    results = setup()
    print(report(results))
    return 1 if any(r.status == "failed" for r in results) else 0
