# FreeFall as an MCP server

FreeFall gives any AI agent eyes and hands on a Windows, macOS or Linux computer: screenshots, clicks and typing,
the accessibility tree of apps and web pages, and precise drawing. Your agent's own model does the
thinking; **FreeFall needs no model and no API key** in this mode.

**Esc stops the agent at once**, on every system. On Windows the screen border also glows and the
agent's pointer is drawn while it works, and where an app allows it (Chrome, Edge, Electron apps, Qt
apps) the agent clicks and draws without moving your mouse.

## Install

- **Windows app:** run `Freefall-Setup.exe` from the
  [latest release](https://github.com/ShaharElhadad/FreeFall/releases/latest). It puts
  `freefall-mcp` on your PATH (open a new terminal afterwards).
- **From source:** `pip install -e .` in a clone, which also installs `freefall-mcp`.
- **Linux (X11, early version):** `pip install -e .` in a clone, plus `xclip` for the clipboard
  (`sudo apt install xclip`). Use an X11 session ("GNOME on Xorg" or your desktop's X11 option at the
  login screen): on Wayland FreeFall only reaches X11 apps. Apps are read through AT-SPI, the desktop's
  accessibility bus, which GTK, Qt, Firefox and LibreOffice support; start Chrome after FreeFall has run
  once (or with `--force-renderer-accessibility`) so it exposes its pages.
  `freefall-mcp --check` says whether everything is reachable.
- **macOS (early version):** `pip install -e .` in a clone, then allow Accessibility and Screen Recording
  for your terminal or agent in System Settings, Privacy & Security.

Check it: `freefall-mcp --help`.

## Connect your agents: one command

```
freefall-mcp setup
```

It finds the AI agents on this computer (Claude Code, Codex, Claude Desktop, Cursor, VS Code,
Windsurf, Gemini CLI) and adds FreeFall to each. Your other settings stay as they are (a `.bak`
copy is kept), and running it again changes nothing. The installer offers the same as a checkbox,
and the tray menu has "Connect to my AI agents". Restart the agent afterwards.

## An agent you are building

Send this one line to Claude Code, Codex or any coding agent, inside your agent's project:

```
Connect the FreeFall MCP server to the AI agent in this project. Run freefall-mcp prompt and follow what it prints.
```

`freefall-mcp prompt` prints exact instructions for the coding agent: the command that starts the
server on this computer, and how to wire it with an `mcpServers` config, the Claude Agent SDK
(Python and TypeScript), the OpenAI Agents SDK or any other MCP stdio client. The FreeFall app
shows the same line, with the full path filled in, in its first-run setup.

## Using it: as simple as saying what to do

The agent does not need coordinates or ids. It reads the screen as text and acts on names:

```
read()                                   -> the page / window as text
type_text("dana@example.com", into="Email")
click(target="Send")                     -> returns the page after the click
press("ctrl+s")   open("notepad")   navigate("https://example.com")   scroll()
```

Screenshots, coordinates, element ids and drawing are there when the agent needs them.

## Or connect an agent by hand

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
| `read` | The screen as text: the web page in a browser, the window's controls elsewhere |
| `click(target=...)`, `type_text(into=...)` | Act on a button, link or field by its visible name |
| `screenshot` | See the screen (optionally with the window's controls and ids) |
| `click`, `move`, `drag`, `scroll` | Pointer actions at screenshot coordinates |
| `type_text`, `press`, `paste` | Keyboard; `paste` drops long or exact text in one step |
| `ui_elements`, `element_action` | Controls of any app by id: fill a field instantly, press a button without the mouse |
| `read_page`, `navigate` | Web pages as text (headings, links, buttons, fields with ids), straight from the browser |
| `draw_shape`, `trace_shape`, `draw_path` | Draw SVG or a traced picture precisely, or freehand strokes |
| `listen` | Hear the user through the microphone; returns what they said (stops when they pause) |
| `transcribe` | A recording (voice message, meeting, video) to text, with speakers and timestamps on request |
| `show_on_screen` | Show the user a speech bubble, an arrow or a circle on the screen (Windows) |
| `zoom`, `wait` | Read small text; wait for something to load |
| `list_windows`, `focus_window`, `open` | Find and switch windows; open apps, files and URLs |
| `wait_for_user` | Ask the user to sign in, enter a code or choose; wait until the screen shows they are done, then carry on |

Every action returns what changed: by default (`observe="auto"`) the web page as text in a browser.
`observe="screenshot"` returns the screen instead, `"none"` nothing.

## Transcription

`listen` and `transcribe` work offline with local Whisper (faster-whisper, installed with FreeFall), no key
needed. With an ElevenLabs or OpenAI key in FreeFall's settings (Voice) they use that service instead
(ElevenLabs also tells speakers apart and adds timestamps). Audio is never stored.

## Safety

- The user sees the agent working (glowing border and pointer) and can stop it with Esc; the agent is
  then told to stop and ask the user.
- Apps you block in FreeFall's settings (password managers by default) cannot be operated.
- Actions are written to a text-only log (no screenshots) if the log is on in settings.
- Agents should ask before consequential actions; FreeFall's instructions to the agent say so.

Options: `freefall-mcp --no-ui` runs without the border and pointer.
