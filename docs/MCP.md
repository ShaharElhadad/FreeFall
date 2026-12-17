# FreeFall as an MCP server

FreeFall gives any AI agent eyes and hands on a Windows computer: screenshots, clicks and typing,
the accessibility tree of apps and web pages, and precise drawing. Your agent's own model does the
thinking; **FreeFall needs no model and no API key** in this mode.

While an agent works, the screen border glows and the agent's pointer is drawn. **Esc stops it at
once.** Where an app allows it (Chrome, Edge, Electron apps, Qt apps), the agent clicks and draws
without moving your mouse.

## Install

- **Windows app:** run `Freefall-Setup.exe` from the
  [latest release](https://github.com/ShaharElhadad/FreeFall/releases/latest). It puts
  `freefall-mcp` on your PATH (open a new terminal afterwards).
- **From source:** `pip install -e .` in a clone, which also installs `freefall-mcp`.

Check it: `freefall-mcp --help`.

## Connect your agent

### Claude Code

```
claude mcp add freefall -- freefall-mcp
```

### Codex CLI

`~/.codex/config.toml`:

```toml
[mcp_servers.freefall]
command = "freefall-mcp"
```

### Claude Desktop

Settings → Developer → Edit config (`claude_desktop_config.json`):

```json
{ "mcpServers": { "freefall": { "command": "freefall-mcp" } } }
```

### Cursor

`.cursor/mcp.json` in a project, or `~/.cursor/mcp.json`:

```json
{ "mcpServers": { "freefall": { "command": "freefall-mcp" } } }
```

### VS Code (GitHub Copilot agent mode)

`.vscode/mcp.json`:

```json
{ "servers": { "freefall": { "type": "stdio", "command": "freefall-mcp" } } }
```

### Gemini CLI, Antigravity and other MCP clients

Most clients take the same `mcpServers` entry: command `freefall-mcp`, no arguments. Clients that
connect over HTTP can use `freefall-mcp --transport streamable-http --port 8765`, then
`http://127.0.0.1:8765/mcp` (it listens on this computer only).

## Tools

| Tool | What it does |
| --- | --- |
| `screenshot` | See the screen (optionally with the window's controls and ids) |
| `click`, `move`, `drag`, `scroll` | Pointer actions at screenshot coordinates |
| `type_text`, `press`, `paste` | Keyboard; `paste` drops long or exact text in one step |
| `ui_elements`, `element_action` | Controls of any app by id: fill a field instantly, press a button without the mouse |
| `read_page`, `navigate` | Web pages as text (headings, links, buttons, fields with ids), straight from the browser |
| `draw_shape`, `trace_shape`, `draw_path` | Draw SVG or a traced picture precisely, or freehand strokes |
| `zoom`, `wait` | Read small text; wait for something to load |
| `list_windows`, `focus_window`, `open` | Find and switch windows; open apps, files and URLs |

Every action tool takes `observe`: `"screenshot"` returns the screen after the action, `"page"` the
web page as text, in the same call.

## Safety

- The user sees the agent working (glowing border and pointer) and can stop it with Esc; the agent is
  then told to stop and ask the user.
- Apps you block in FreeFall's settings (password managers by default) cannot be operated.
- Actions are written to a text-only log (no screenshots) if the log is on in settings.
- Agents should ask before consequential actions; FreeFall's instructions to the agent say so.

Options: `freefall-mcp --no-ui` runs without the border and pointer.
