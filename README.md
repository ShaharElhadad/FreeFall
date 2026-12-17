<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.png">
    <img src="docs/logo-light.png" alt="FreeFall" width="140">
  </picture>
</p>

# FreeFall: eyes and hands on your computer for any AI agent

**Windows · macOS · Linux**

FreeFall lets an AI agent see your screen and use your apps: it reads windows and web pages,
clicks, types, scrolls and switches apps, while you watch and can stop it with `Esc` at any moment.
Connect it to **Claude Code, Codex, Grok Build, Antigravity, Cursor, Claude Desktop, VS Code, Gemini CLI or an agent you build**
over MCP, with no API key of its own, or talk to it directly with your voice.

![FreeFall at work: the command bar asks for approval before sending an email](docs/preview.png)

### Connect it in one line

| Agent | Run in a terminal |
|---|---|
| Claude Code | `claude mcp add --scope user freefall -- freefall-mcp` |
| Codex | `codex mcp add freefall -- freefall-mcp` |
| Every agent on this computer | `freefall-mcp setup` |
| **An agent you are building** | Tell Claude Code or Codex in its project: *"Connect the FreeFall MCP server to the AI agent in this project. Run `freefall-mcp prompt` and follow what it prints."* |

Download the installer from [Releases](https://github.com/ShaharElhadad/FreeFall/releases/latest).
Works on **Windows 10/11, macOS and Linux (X11)**; macOS and Linux are newer and still being tested on more machines. Details: [docs/MCP.md](docs/MCP.md).

[![CI](https://github.com/ShaharElhadad/FreeFall/actions/workflows/windows.yml/badge.svg)](https://github.com/ShaharElhadad/FreeFall/actions/workflows/windows.yml)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)

**עברית למטה · English below**

---

## עברית

FreeFall היא אפליקציית Windows שמאפשרת לדבר אל המחשב (או להקליד לו) ולראות אותו מבצע את העבודה בזמן אמת. היא רואה את המסך, לוחצת, מקלידה, גוללת ועוברת בין אפליקציות. אפשר לקטוע אותה באמצע ולתקן ("לא, את הקובץ השני"), להשהות או לעצור בכל רגע.

זה בנייה מקורית (clean-room) לפי ההתנהגות הפומבית של Skydive של OpenAI, שיצאה ל-Mac בלבד. לא נעשה שימוש בקוד, בעיצוב או בנכסים של OpenAI, והפרויקט אינו קשור ל-OpenAI.

### מה יש בה

| יכולת | איך זה עובד ב-FreeFall |
|---|---|
| דיבור או הקלדה | `Ctrl+Alt+Space` פותח את סרגל הפקודות. המיקרופון מאזין ברציפות ומזהה סוף משפט אוטומטית |
| שליטה במחשב בזמן אמת | צילומי מסך בזיכרון בלבד, ולחיצות והקלדות דרך `SendInput` של Windows. הקלדה ב-Unicode, כך שעברית עובדת בכל פריסת מקלדת |
| תיקון תוך כדי עבודה | אפשר פשוט לדבר. הבקשה שבדרך למודל מבוטלת, הפעולות שנותרו נעצרות, והתיקון נשלח למודל |
| אתה בשליטה | `Esc` (מקש פיזי) עוצר מיד. תזוזה של העכבר או הקלדה שלך משהות את העבודה ("המשך" ממשיך). מסגרת זוהרת סביב המסך וגל קטן בכל לחיצה מראים מה קורה |
| אישורים | לפני שליחה, רכישה, מחיקה או שינוי הגדרות מופיע כרטיס **Allow / Don't allow**. אפשר גם לענות בקול: "כן" / "לא" |
| מהירות | Default / Fast / Fastest. משנים את עומק החשיבה, את מצב המהירות של הספק, את רזולוציית צילום המסך ואת זמני ההמתנה |
| פרטיות | צילומי מסך ואודיו לא נשמרים לדיסק. רק יומן טקסט של הפעולות (אפשר לכבות) |
| אפליקציות חסומות | רשימת אפליקציות שהסוכן לא יפעיל לעולם (מנהלי סיסמאות כברירת מחדל) |
| קריאת המסך כמבנה | דרך UI Automation של Windows, המודל מקבל את רשימת הכפתורים, השדות, התפריטים ופריטי הרשימה, עם שם, ערך ומיקום מדויק. הוא פועל לפי מזהה (לחיצה, Invoke, מילוי שדה מיידי, סימון, בחירה) במקום לנחש פיקסלים. שדות סיסמה לא נקראים ולא ממולאים |
| ביצוע תוך כדי חשיבה | כל פעולה מתחילה ברגע שהמודל סיים לכתוב אותה, בזמן שהוא עדיין כותב את הפעולות הבאות |
| ציור מדויק | הכלי `draw_path`: קריאה אחת מציירת קווים רציפים, עקומות וצורות סגורות. אחרי ציור או זום, צילומי המסך עוברים לרזולוציה מלאה (פיקסל אחד לאחד במסכי 1080p ו-1440p) |
| הדבקה במקום הקלדה | הכלי `paste_text` מדביק טקסט ארוך או תוכן מובנה (טבלאות, קוד, צורות של Excalidraw) בפעולה אחת, ומחזיר את מה שהיה קודם ב-clipboard |
| מדידת ביצועים | `python -m freefall --benchmark`: שש משימות קבועות (ציור, הקלדה, לחיצות, טופס, טבלה, מעבר בין חלונות) עם מדידת זמן ודיוק |
| שני ספקי AI | Claude (`claude-opus-5-5`, ה-computer toolset) או OpenAI (הכלי `computer` ב-Responses API) |

### התקנה

1. Python 3.10 ומעלה ב-Windows 10 (גרסה 2004 ומעלה) או Windows 11.
2. ```powershell
   git clone https://github.com/ShaharElhadad/FreeFall
   cd FreeFall
   pip install -e .
   # אופציונלי: זיהוי דיבור מקומי בלי ענן
   pip install -e ".[local-voice]"
   ```
3. מפתח API (הוא נשמר ב-Windows Credential Manager, לא בקובץ):
   - **Claude**: מריצים `ant auth login`, או מגדירים `ANTHROPIC_API_KEY`, או מזינים מפתח בהגדרות.
   - **OpenAI**: מגדירים `OPENAI_API_KEY` או מזינים מפתח בהגדרות. המפתח הזה משמש גם לזיהוי דיבור.
4. הרצה: `python -m freefall`, או `FreeFall.exe` מתוך ה-artifact של GitHub Actions (בלשונית Actions, בהרצה האחרונה).
5. בדיקה עצמית בלי AI: `python -m freefall --selftest`, או מתפריט המגש ← "בדיקה עצמית" (כולל בדיקת UI Automation; הדוח נשמר ב-`%APPDATA%\FreeFall\selftest.txt`)
6. קול: עם מפתח ElevenLabs (בהגדרות ← קול) הזיהוי וההקראה עוברים ל-ElevenLabs; בלי מפתח נעשה שימוש ב-OpenAI / Whisper מקומי ובקול של Windows.

### שימוש

- `Ctrl+Alt+Space`: לפתוח את הסרגל, או להתמקד בו כדי להקליד תיקון.
- לדבר או להקליד, למשל: "תפתח את Excel ותסכם את העמודה B", או "תשלח לדנה מייל שאני מאחר ב-10 דקות".
- `Esc`: עצירה. תזוזה של העכבר: השהיה.
- ⋯ ← New conversation: התחלת שיחה חדשה. ⋯ ← Settings: הגדרות.

### מדידת מהירות ודיוק

```powershell
python -m freefall --benchmark                       # כל המשימות, לפי ההגדרות שלך
python -m freefall --benchmark --speed fastest --runs 3
python -m freefall --benchmark --tasks draw --provider openai --model <model>
```

נפתח חלון עם שש משימות: להעתיק ציור (שורטט במיוחד לבדיקה) לריבוע ריק, להקליד פסקה בעברית ובאנגלית, ללחוץ על שמונה עיגולים לפי הסדר, למלא טופס של 9 שדות ולשלוח, למיין טבלה לפי מחיר ולהזין סכום, ולהעתיק קודים מחלון שני. לכל משימה נמדדים זמן כולל, מספר צעדים, זמן מודל, זמן עד התגובה הראשונה, זמן ביצוע, טוקנים וציון דיוק. הדוח נשמר ב-`%APPDATA%\FreeFall\benchmarks`. אם תשלח לי את הקובץ, אוכל לראות איפה הזמן הולך.

### מגבלות ידועות

- Windows חוסם הזרקת קלט לחלונות שרצים כמנהל (UAC), אלא אם גם FreeFall רץ כמנהל. מסך האישור המאובטח של UAC לא נגיש לאף תוכנה.
- זיהוי דיבור דורש מפתח OpenAI או את התוסף המקומי (`local-voice`). בלי אחד מהם אפשר רק להקליד.
- שם מודל ה-OpenAI ניתן לשינוי בהגדרות (ברירת המחדל: `gpt-5.4`). צריך לבחור מודל שתומך בכלי `computer`.
- הקוד נבדק בבדיקות אוטומטיות (כולל CI על Windows אמיתי), אבל לא מול ה-API החי של אף אחד מהספקים. ההרצה הראשונה עם מפתח היא הבדיקה האמיתית.

---

## English

FreeFall lets you talk to (or type at) your Windows PC and watch it do the work in real time. It sees the screen and clicks, types, scrolls and switches apps. You can interrupt mid-task with a correction ("no, the other file"), pause it, or stop it at any moment.

It is an original, clean-room build modelled on the publicly described behaviour of OpenAI's Mac-only Skydive. It uses no OpenAI code, design or assets, and it is not affiliated with OpenAI.

### Features

- **Designed UI.** Implements the FreeFall design from Figma: a floating capsule with a detached mic, a status circle whose colour is the meaning (blue AI, orange needs approval, green done, red error), state cards (live transcript with voice bars, working steps, slide-to-approve, done, error), and a blue "pointer with tag" AI cursor. Light, dark or match Windows; Hebrew right-to-left by default, English optional; Heebo font bundled (OFL).
- **First-run onboarding and settings.** Five onboarding steps (welcome, connect your agents in one line, mic test and language, look and shortcut, safety) and a settings window whose changes apply immediately.
- **Speak or type.** `Ctrl+Alt+Space` summons the command bar. The mic listens continuously, with automatic end-of-utterance detection (ElevenLabs Scribe, OpenAI transcription or offline faster-whisper). Replies can be read aloud with an ElevenLabs voice, falling back to the Windows voice.
- **Real-time control.** In-memory screenshots (mss), raw `SendInput` injection, Unicode typing (any language, any keyboard layout), and per-monitor DPI-correct coordinates.
- **Live corrections.** A new instruction cancels the in-flight model request, skips the rest of the current action batch, and goes to the model as a correction.
- **You stay in control.** Physical `Esc` stops it. Your own mouse or keyboard use pauses it ("continue" resumes). FreeFall's own injected input is ignored by these hooks. A glowing screen border and click ripples show what it's doing. FreeFall's windows are excluded from its own screenshots, and clicks that land on them pass through to the app underneath.
- **Confirmations.** A `confirm_action` tool makes the model ask before sending, buying, deleting, changing settings or submitting personal data. You answer with buttons or by voice (yes/no in English or Hebrew). OpenAI `pending_safety_checks` go through the same card.
- **Speeds.** Default / Fast / Fastest change the thinking effort, the provider's fast mode, the screenshot budget and the settle delays. After every batch a fresh screenshot is attached to the last result, which saves one round trip per step.
- **Privacy.** Screenshots and audio never touch the disk. There is an optional text-only action log (`%APPDATA%\FreeFall\logs`).
- **Blocked apps.** The agent refuses to operate apps on this list (password managers by default).
- **Reads the screen as structure.** Windows UI Automation gives the model the active window's buttons, fields, menus, list items and checkboxes, with names, values and exact boxes. The list is attached to screenshots, except in Fastest, where it's available on request via `ui_elements`. The model acts by id with `element_action`: click, invoke, set_value (fills a field instantly), toggle, select, expand. Password fields are never read or filled.
- **Pipelined execution.** Each action starts as soon as the model finishes writing it, while the rest of the turn is still being generated. If you interrupt mid-turn, the model is told which actions already ran.
- **Precise drawing.** The `draw_path` tool draws whole strokes, curves (`smooth`) and closed shapes in one call, and always releases the button, even when stopped mid-drawing. After drawing or zooming, screenshots switch to full resolution (1:1 pixels on 1080p and 1440p screens) for the next few steps.
- **Paste instead of type.** The `paste_text` tool pastes long or exact content (paragraphs, code, tab-separated tables, Excalidraw shape JSON) in one action. Your previous clipboard text is restored, and the paste is kept out of Windows clipboard history.
- **Benchmark.** `--benchmark` measures speed and accuracy on six fixed offline tasks (see below).
- **Two providers.** Claude via the Messages API `computer_toolset_20260801` (adaptive thinking with progress updates, server-side refusal fallback, fast mode), or OpenAI via the Responses API `computer` tool.

### Install & run

```powershell
pip install -e .                  # Python 3.10+, Windows 10 2004+ / 11
pip install -e ".[local-voice]"   # optional offline speech recognition
ant auth login                    # or set ANTHROPIC_API_KEY / OPENAI_API_KEY
python -m freefall                # or run FreeFall.exe from the CI artifact
python -m freefall --selftest     # capture + input + UI Automation check, no AI calls
```

### Benchmark

```powershell
python -m freefall --benchmark                          # all tasks, your settings
python -m freefall --benchmark --speed fastest --runs 3
python -m freefall --benchmark --tasks draw --provider openai --model <model>
python -m freefall --benchmark --scripted               # no model, checks the harness
```

A benchmark window runs six tasks:

- **draw:** copy an original test emblem into an empty square. Scored as F1 of the drawn ink against the outline, within a 2.5% tolerance.
- **type:** enter a mixed Hebrew and English paragraph exactly.
- **click:** click eight numbered targets in order.
- **form:** fill nine fields of different kinds (text, dropdown, radio, checkbox, notes), then submit.
- **table:** sort a table by price, highest first (two header clicks), then enter the column total.
- **windows:** copy five codes from a second window into the main one.

Per task it reports wall time, steps, model time, mean time to first token, non-overlapped execution time, pipelined actions, tokens and the accuracy score. The JSON report goes to `%APPDATA%\FreeFall\benchmarks`.

### Architecture

```
freefall/
  app.py               Qt controller: tray, hotkey, voice, glow, focus handling
  session.py           agent loop thread: corrections, pause/stop, confirmations
  agent/base.py        provider-neutral interface + system prompt
  agent/anthropic_backend.py   Claude computer toolset
  agent/openai_backend.py      OpenAI Responses `computer` tool
  executor.py          runs actions; drawing, paste, precise mode, elements; blocked apps
  uia.py               Windows UI Automation: element lists and element actions
  bench.py             offline speed/accuracy benchmark
  actions.py           provider-neutral actions + key-name parsing
  winput.py            SendInput driver (Unicode typing, tagged events)
  winhooks.py          global hotkey + low-level hooks (Esc stop, takeover pause)
  winutil.py           foreground app, capture exclusion, focus restore, DPI
  screen.py/geometry.py  capture, model-size scaling, coordinate mapping
  voice.py / tts.py    mic + VAD + transcription; optional SAPI read-aloud
  ui/                  command bar, screen glow, settings, icon
```

### Development

```bash
pip install -e ".[dev]"
QT_QPA_PLATFORM=offscreen pytest -q   # cross-platform unit tests
pytest -q tests/windows               # real SendInput/capture tests (Windows)
pyinstaller packaging/freefall.spec   # builds dist/FreeFall/FreeFall.exe
```

The GitHub Actions workflow runs everything above on `windows-latest`, and uploads `FreeFall.exe` as an artifact. It includes an end-to-end typing test into Notepad and a scripted benchmark that draws, pastes and clicks into the benchmark window with real input.

### Known limitations

- Windows blocks input injection into elevated (admin) windows unless FreeFall also runs elevated. The UAC secure desktop can't be automated by any app.
- Voice needs an OpenAI key or the `local-voice` extra. Without either, type instead.
- The OpenAI model is configurable (default `gpt-5.4`); pick one that supports the `computer` tool.
- Everything is covered by automated tests (including CI on real Windows), but none of it has been run against either provider's live API yet. Your first run with a key is the real end-to-end test.

---

## רישיון · License

**עברית:** FreeFall היא תוכנה חופשית ברישיון [GNU AGPL-3.0](LICENSE). מותר להשתמש בה, לשנות ולהפיץ אותה, בתנאי שגרסה ששונתה (גם כזו שמופעלת כשירות ברשת) מפורסמת עם כל קוד המקור שלה באותו רישיון. השם **FreeFall** והלוגו אינם חלק מהרישיון: ראו את [מדיניות הסימן המסחרי](TRADEMARKS.md). לארגונים שזקוקים לרישיון מסחרי אפשר לפנות דרך issue במאגר.

**English:** FreeFall is free software under the [GNU AGPL-3.0](LICENSE). You may use, modify and
share it; a modified version you distribute or offer over a network must come with its complete
source code under the same license. Agents that connect to FreeFall over MCP are separate programs
and are not affected. The **FreeFall** name and logo are not covered by the license: see the
[trademark policy](TRADEMARKS.md). Organisations that need a commercial license can ask in an issue.
Contributions: see [CONTRIBUTING.md](CONTRIBUTING.md). Bundled components:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Copyright (C) 2026 Shahar Elhadad and FreeFall contributors.
