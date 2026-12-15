# Freefall: voice-controlled computer use for Windows

![Freefall at work: the command bar asks for approval before sending an email](docs/preview.png)

**עברית למטה · English below**

---

## עברית

Freefall היא אפליקציית Windows שמאפשרת לדבר אל המחשב (או להקליד לו) ולראות אותו מבצע את העבודה בזמן אמת. היא רואה את המסך, לוחצת, מקלידה, גוללת ועוברת בין אפליקציות. אפשר לקטוע אותה באמצע ולתקן ("לא, את הקובץ השני"), להשהות או לעצור בכל רגע.

זה בנייה מקורית (clean-room) לפי ההתנהגות הפומבית של Skydive של OpenAI, שיצאה ל-Mac בלבד. לא נעשה שימוש בקוד, בעיצוב או בנכסים של OpenAI, והפרויקט אינו קשור ל-OpenAI.

### מה יש בה

| יכולת | איך זה עובד ב-Freefall |
|---|---|
| דיבור או הקלדה | `Ctrl+Alt+Space` פותח את סרגל הפקודות. המיקרופון מאזין ברציפות ומזהה סוף משפט אוטומטית |
| שליטה במחשב בזמן אמת | צילומי מסך בזיכרון בלבד, ולחיצות והקלדות דרך `SendInput` של Windows. הקלדה ב-Unicode, כך שעברית עובדת בכל פריסת מקלדת |
| תיקון תוך כדי עבודה | אפשר פשוט לדבר. הבקשה שבדרך למודל מבוטלת, הפעולות שנותרו נעצרות, והתיקון נשלח למודל |
| אתה בשליטה | `Esc` (מקש פיזי) עוצר מיד. תזוזה של העכבר או הקלדה שלך משהות את העבודה ("המשך" ממשיך). מסגרת זוהרת סביב המסך וגל קטן בכל לחיצה מראים מה קורה |
| אישורים | לפני שליחה, רכישה, מחיקה או שינוי הגדרות מופיע כרטיס **Allow / Don't allow**. אפשר גם לענות בקול: "כן" / "לא" |
| מהירות | Default / Fast / Fastest. משנים את עומק החשיבה, את מצב המהירות של הספק, את רזולוציית צילום המסך ואת זמני ההמתנה |
| פרטיות | צילומי מסך ואודיו לא נשמרים לדיסק. רק יומן טקסט של הפעולות (אפשר לכבות) |
| אפליקציות חסומות | רשימת אפליקציות שהסוכן לא יפעיל לעולם (מנהלי סיסמאות כברירת מחדל) |
| שני ספקי AI | Claude (`claude-opus-5-5`, ה-computer toolset) או OpenAI (הכלי `computer` ב-Responses API) |

### התקנה

1. Python 3.10 ומעלה ב-Windows 10 (גרסה 2004 ומעלה) או Windows 11.
2. ```powershell
   git clone https://github.com/ShaharElhadad/skydive-windows
   cd skydive-windows
   pip install -e .
   # אופציונלי: זיהוי דיבור מקומי בלי ענן
   pip install -e ".[local-voice]"
   ```
3. מפתח API (הוא נשמר ב-Windows Credential Manager, לא בקובץ):
   - **Claude**: מריצים `ant auth login`, או מגדירים `ANTHROPIC_API_KEY`, או מזינים מפתח בהגדרות.
   - **OpenAI**: מגדירים `OPENAI_API_KEY` או מזינים מפתח בהגדרות. המפתח הזה משמש גם לזיהוי דיבור.
4. הרצה: `python -m freefall`, או `Freefall.exe` מתוך ה-artifact של GitHub Actions (בלשונית Actions, בהרצה האחרונה).
5. בדיקה עצמית בלי AI: `python -m freefall --selftest`

### שימוש

- `Ctrl+Alt+Space`: לפתוח את הסרגל, או להתמקד בו כדי להקליד תיקון.
- לדבר או להקליד, למשל: "תפתח את Excel ותסכם את העמודה B", או "תשלח לדנה מייל שאני מאחר ב-10 דקות".
- `Esc`: עצירה. תזוזה של העכבר: השהיה.
- ⋯ ← New conversation: התחלת שיחה חדשה. ⋯ ← Settings: הגדרות.

### מגבלות ידועות

- Windows חוסם הזרקת קלט לחלונות שרצים כמנהל (UAC), אלא אם גם Freefall רץ כמנהל. מסך האישור המאובטח של UAC לא נגיש לאף תוכנה.
- זיהוי דיבור דורש מפתח OpenAI או את התוסף המקומי (`local-voice`). בלי אחד מהם אפשר רק להקליד.
- שם מודל ה-OpenAI ניתן לשינוי בהגדרות (ברירת המחדל: `gpt-5.4`). צריך לבחור מודל שתומך בכלי `computer`.
- הקוד נבדק בבדיקות אוטומטיות (כולל CI על Windows אמיתי), אבל לא מול ה-API החי של אף אחד מהספקים. ההרצה הראשונה עם מפתח היא הבדיקה האמיתית.

---

## English

Freefall lets you talk to (or type at) your Windows PC and watch it do the work in real time. It sees the screen and clicks, types, scrolls and switches apps. You can interrupt mid-task with a correction ("no, the other file"), pause it, or stop it at any moment.

It is an original, clean-room build modelled on the publicly described behaviour of OpenAI's Mac-only Skydive. It uses no OpenAI code, design or assets, and it is not affiliated with OpenAI.

### Features

- **Speak or type.** `Ctrl+Alt+Space` summons the command bar. The mic listens continuously, with automatic end-of-utterance detection (OpenAI transcription or offline faster-whisper).
- **Real-time control.** In-memory screenshots (mss), raw `SendInput` injection, Unicode typing (any language, any keyboard layout), and per-monitor DPI-correct coordinates.
- **Live corrections.** A new instruction cancels the in-flight model request, skips the rest of the current action batch, and goes to the model as a correction.
- **You stay in control.** Physical `Esc` stops it. Your own mouse or keyboard use pauses it ("continue" resumes). Freefall's own injected input is ignored by these hooks. A glowing screen border and click ripples show what it's doing. Freefall's windows are excluded from its own screenshots, and clicks that land on them pass through to the app underneath.
- **Confirmations.** A `confirm_action` tool makes the model ask before sending, buying, deleting, changing settings or submitting personal data. You answer with buttons or by voice (yes/no in English or Hebrew). OpenAI `pending_safety_checks` go through the same card.
- **Speeds.** Default / Fast / Fastest change the thinking effort, the provider's fast mode, the screenshot budget and the settle delays. After every batch a fresh screenshot is attached to the last result, which saves one round trip per step.
- **Privacy.** Screenshots and audio never touch the disk. There is an optional text-only action log (`%APPDATA%\Freefall\logs`).
- **Blocked apps.** The agent refuses to operate apps on this list (password managers by default).
- **Two providers.** Claude via the Messages API `computer_toolset_20260801` (adaptive thinking with progress updates, server-side refusal fallback, fast mode), or OpenAI via the Responses API `computer` tool.

### Install & run

```powershell
pip install -e .                  # Python 3.10+, Windows 10 2004+ / 11
pip install -e ".[local-voice]"   # optional offline speech recognition
ant auth login                    # or set ANTHROPIC_API_KEY / OPENAI_API_KEY
python -m freefall                # or run Freefall.exe from the CI artifact
python -m freefall --selftest     # capture + input check, no AI calls
```

### Architecture

```
freefall/
  app.py               Qt controller: tray, hotkey, voice, glow, focus handling
  session.py           agent loop thread: corrections, pause/stop, confirmations
  agent/base.py        provider-neutral interface + system prompt
  agent/anthropic_backend.py   Claude computer toolset
  agent/openai_backend.py      OpenAI Responses `computer` tool
  executor.py          runs actions; blocked apps; click pass-through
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
pyinstaller packaging/freefall.spec   # builds dist/Freefall/Freefall.exe
```

The GitHub Actions workflow runs everything above on `windows-latest`, including an end-to-end typing test into Notepad, and uploads `Freefall.exe` as an artifact.

### Known limitations

- Windows blocks input injection into elevated (admin) windows unless Freefall also runs elevated. The UAC secure desktop can't be automated by any app.
- Voice needs an OpenAI key or the `local-voice` extra. Without either, type instead.
- The OpenAI model is configurable (default `gpt-5.4`); pick one that supports the `computer` tool.
- Everything is covered by automated tests (including CI on real Windows), but none of it has been run against either provider's live API yet. Your first run with a key is the real end-to-end test.
