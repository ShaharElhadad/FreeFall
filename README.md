<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.png">
    <img src="docs/logo-light.png" alt="FreeFall" width="140">
  </picture>
</p>

# FreeFall: eyes and hands on your computer for any AI agent

**Windows · macOS · Linux**

[![CI](https://github.com/ShaharElhadad/FreeFall/actions/workflows/windows.yml/badge.svg)](https://github.com/ShaharElhadad/FreeFall/actions/workflows/windows.yml)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)

FreeFall lets an AI agent see your screen and use your apps. It reads windows and web pages as text,
clicks and types by the names of buttons and fields, and works in any app on the computer, while you
watch and can stop it with `Esc` at any moment. Connect it to **Claude Code, Codex, Grok Build,
Antigravity, Cursor, Claude Desktop, VS Code, Gemini CLI or an agent you build** over MCP. It needs no
API key of its own: your agent does the thinking. Or talk to it directly with your voice.

![FreeFall at work: the agent's pointer clicks Send while it tells the user what it is doing](docs/preview.png)

**[עברית למטה](#עברית)**

## Connect it in one line

| Agent | Run in a terminal |
|---|---|
| Claude Code | `claude mcp add --scope user freefall -- freefall-mcp` |
| Codex | `codex mcp add freefall -- freefall-mcp` |
| Every agent on this computer | `freefall-mcp setup` |
| **An agent you are building** | Tell Claude Code or Codex in its project: *"Connect the FreeFall MCP server to the AI agent in this project. Run `freefall-mcp prompt` and follow what it prints."* |

Cursor, Claude Desktop, VS Code, Gemini CLI, Antigravity and any other MCP client: see
[docs/MCP.md](docs/MCP.md). `freefall-mcp prompt` prints the exact wiring for the Claude Agent SDK,
the OpenAI Agents SDK and plain `mcpServers` configs.

## Install

| | How |
|---|---|
| **Windows 10/11** | Run `Freefall-Setup.exe` from the [latest release](https://github.com/ShaharElhadad/FreeFall/releases/latest). It puts `freefall-mcp` on your PATH and can connect your agents for you. |
| **macOS** (early) | `pip install -e .` in a clone, then allow Accessibility and Screen Recording for your terminal or agent (System Settings, Privacy & Security). |
| **Linux** (early, X11) | `pip install -e .` in a clone, plus `xclip` for the clipboard. Use an X11 session ("GNOME on Xorg" at the login screen); Wayland is not supported yet. |

`freefall-mcp --check` says whether everything it needs is reachable.

## What your agent can do with it

- **Read the screen as text.** `read` returns the web page in a browser (headings, text, links, fields)
  and the controls and text of any other window. Much cheaper than a screenshot.
- **Act by name.** `click(target="Send")`, `type_text("hello", into="Message")`: no coordinates to guess.
- **Any app.** Through each system's accessibility layer: UI Automation on Windows, the Accessibility API
  on macOS, AT-SPI on Linux. Office, File Explorer, Settings, VS Code, Slack, Teams, browsers. Apps that
  expose nothing (games, remote desktops) still work through screenshots and coordinates.
- **See when it needs to.** `screenshot`, `zoom` for small text.
- **Show you what it means.** `show_on_screen` puts a speech bubble, an arrow or a circle on your screen (Windows).
- **Draw.** SVG shapes, traced pictures and freehand strokes, precisely.
- **Hear and transcribe.** `listen` takes what you say through the microphone; `transcribe` turns a
  recording into text. Offline with Whisper by default, no key needed.
- **Windows and apps.** `list_windows`, `focus_window`, `open` (apps, files and URLs).
- **Hand over to the user.** `wait_for_user` asks the user to sign in (or enter a code) and carries on by itself once they have.

Every action answers with what changed, as a short line of text by default, so an agent rarely needs a
screenshot. Full tool list: [docs/MCP.md](docs/MCP.md#tools).

## What it costs in tokens

Measured inside Claude Code itself (`claude -p` reports exact usage), on a small test window on Linux:

| | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 | Fable 5.2 |
|---|---|---|---|---|
| FreeFall connected, unused | +995 | +995 | +995 | +995 |
| Task: type into a field, click Send, read the result (6 steps) | +2,250 | +1,976 | +2,533 | +1,875 |
| One screenshot (1600×900) | +2,446 | +2,391 | +2,399 | +2,386 |
| Time for the task | 11 s | 7 s | 8 s | 8 s |

A click or a typed field adds about 25 tokens; reading a window a few hundred; a full web page up to
about 3,000. What uses your plan most is the number of steps, because Claude Code reads the whole
conversation again at each one; acting by name saves steps. Measure your own apps and browser with
`python packaging/measure_tokens.py`.

## You stay in control

- **Esc stops the agent at once** on every system, and the agent is told to stop and ask you.
- On Windows, a glowing border and FreeFall's own pointer show when an agent is working, and where an app
  allows it the agent clicks and types without moving your mouse.
- Apps on the blocked list (password managers by default) cannot be operated. Password fields are never
  read or filled.
- Screenshots and audio never touch the disk. An optional text-only action log can be turned off.
- Windows does not let any program drive admin windows unless it runs as admin too, nor the UAC prompt.

## Talk to it directly (Windows app)

The FreeFall app is a voice and typing assistant for the whole computer: `Ctrl+Space` brings up the
command bar, you say or type what you want, and you watch it happen. Speech is recognised offline
(faster-whisper), in 13 interface languages. It uses its own agent (Claude or OpenAI, with your API key)
or none at all when you only use it through your agents. Light and dark themes, a slide-to-approve card
before sending, buying or deleting, live corrections while it works, and a benchmark
(`python -m freefall --benchmark`).

## Development

```bash
pip install -e ".[dev]"
QT_QPA_PLATFORM=offscreen pytest -q --ignore=tests/windows --ignore=tests/mac --ignore=tests/linux
```

`tests/windows`, `tests/mac` and `tests/linux` drive real input, screenshots and accessibility on each
system. CI runs all three on every push and builds the Windows installer. Layout: `freefall/mcp_server.py`
(the MCP tools), `freefall/executor.py` (actions), `freefall/uia.py`, `freefall/mac/`, `freefall/linux/`
(each system's input and accessibility), `freefall/ui/` (the app).

Contributions are welcome: [CONTRIBUTING.md](CONTRIBUTING.md). Security problems: please report them
privately ([SECURITY.md](SECURITY.md)).

## License

FreeFall is free software under the [GNU AGPL-3.0](LICENSE). You may use, modify and share it; a modified
version you distribute or offer over a network must come with its complete source code under the same
license. Agents that connect to FreeFall over MCP are separate programs and are not affected. The
**FreeFall** name and logo are not covered by the license: see the [trademark policy](TRADEMARKS.md).
Organisations that need a commercial license can ask in an issue. Bundled components:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Copyright (C) 2026 Shahar Elhadad and FreeFall contributors.

---

<div dir="rtl">

## עברית

FreeFall נותן לכל סוכן AI עיניים וידיים במחשב: הוא קורא חלונות ודפי אינטרנט כטקסט, לוחץ ומקליד לפי
השמות של הכפתורים והשדות, ועובד בכל אפליקציה במחשב, בזמן שאתם רואים הכול ויכולים לעצור אותו ב-`Esc`
בכל רגע. מחברים אותו ל-Claude Code, Codex, Grok Build, Antigravity, Cursor, Claude Desktop, VS Code,
Gemini CLI או לסוכן שאתם בונים, דרך MCP. הוא לא צריך מפתח API משלו: הסוכן שלכם עושה את החשיבה. אפשר גם
לדבר איתו ישירות בקול.

**עובד על Windows, macOS ו-Linux.** ב-Windows יש מתקין; ב-macOS וב-Linux (X11) זו גרסה מוקדמת.

### חיבור בשורה אחת

- **Claude Code:** `claude mcp add --scope user freefall -- freefall-mcp`
- **Codex:** `codex mcp add freefall -- freefall-mcp`
- **כל הסוכנים שבמחשב:** `freefall-mcp setup`
- **סוכן שאתם בונים:** שולחים ל-Claude Code או ל-Codex בתוך הפרויקט שלו: "Connect the FreeFall MCP server
  to the AI agent in this project. Run `freefall-mcp prompt` and follow what it prints."

### כמה זה עולה בטוקנים

נמדד בתוך Claude Code עצמו: חיבור FreeFall מוסיף כ-1,000 טוקנים לשיחה, משימה קצרה (הקלדה בשדה, לחיצה
וקריאת התוצאה) כ-2,000 עד 2,500, וצילום מסך כ-2,400. לחיצה או הקלדה עולה כ-25 טוקנים. משימה של 6
צעדים לקחה 7 עד 11 שניות בכל מודלי Claude. מה שמכלה הכי הרבה מהמנוי הוא מספר הצעדים, ולכן פעולה לפי שם
חוסכת. למדידה על המחשב שלכם: `python packaging/measure_tokens.py`.

### אתם בשליטה

Esc עוצר את הסוכן מיד בכל מערכת. ב-Windows גם מסגרת זוהרת והסמן של FreeFall מראים מתי סוכן עובד. אפליקציות ברשימה החסומה (מנהלי
סיסמאות כברירת מחדל) לא נשלטות, ושדות סיסמה לא נקראים ולא ממולאים. צילומי מסך ואודיו לא נשמרים לדיסק.

### האפליקציה (Windows)

`Ctrl+Space` פותח את סרגל הפקודות: אומרים או מקלידים מה רוצים ורואים את זה קורה. זיהוי הדיבור עובד
מקומית בלי מפתח, והממשק זמין ב-13 שפות, כולל עברית.

### רישיון

תוכנה חופשית ברישיון [GNU AGPL-3.0](LICENSE). השם **FreeFall** והלוגו אינם חלק מהרישיון: ראו את
[מדיניות הסימן המסחרי](TRADEMARKS.md).

</div>
