"""User-facing strings. Hebrew is the default; English is available."""

from __future__ import annotations

from PySide6.QtCore import Qt

HE = {
    # bar
    "placeholder": "מה לעשות? אפשר לדבר או להקליד",
    "title.idle": "Freefall", "title.listening": "מקשיב", "title.thinking": "חושב", "title.acting": "עובד",
    "title.confirming": "ממתין לאישור", "title.paused": "מושהה", "title.done": "בוצע", "title.error": "לא הצלחתי",
    "speed.default": "רגיל", "speed.fast": "מהיר", "speed.fastest": "הכי מהיר",
    "tip.stop": "עצירה (Esc)", "tip.mic": "מיקרופון", "tip.speed": "מהירות", "tip.more": "עוד", "tip.attach": "צירוף קבצים", "files.only": "הנה הקבצים",
    "menu.new": "שיחה חדשה", "menu.settings": "הגדרות…", "menu.hide": "הסתר",
    # cards
    "listening.hint": "אפשר להמשיך לדבר כדי לתקן. Esc לעצירה.",
    "working.lead": "עובד על זה.", "working.steps": "צעדים",
    "confirm.chip": "ממתין לאישור", "confirm.lead": "לפני שאני ממשיך:", "confirm.slide": "החלק כדי לאשר",
    "confirm.deny": "לא עכשיו", "confirm.hint": "אפשר גם לומר ״כן״ או ״לא״ · Esc לביטול",
    "paused.lead": "השהיתי כי השתמשת בעכבר או במקלדת.", "paused.bold": "להמשיך מאיפה שעצרתי?",
    "paused.resume": "המשך", "paused.new": "הוראה חדשה",
    "done.lead": "סיימתי.", "done.new": "בקשה חדשה", "done.close": "סגור", "done.sec": "שנ׳", "done.steps": "צעדים",
    "error.chip": "שגיאה", "error.lead": "משהו השתבש.", "error.retry": "נסה שוב", "error.close": "סגור",
    # cursor tag
    "cursor.click": "לוחץ", "cursor.double_click": "לוחץ פעמיים", "cursor.triple_click": "בוחר",
    "cursor.move": "מצביע", "cursor.scroll": "גולל", "cursor.drag": "גורר", "cursor.drop": "משחרר",
    "cursor.draw": "מצייר", "cursor.mouse_down": "לוחץ", "cursor.mouse_up": "משחרר",
    # voice
    "voice.unavailable": "הקול לא זמין: צריך מפתח ElevenLabs או OpenAI, או את התוסף המקומי. אפשר להקליד.",
    "voice.mic_error": "המיקרופון לא זמין: {e}",
    "takeover": "השתמשת בעכבר או במקלדת. אמור ״המשך״ או תן הוראה חדשה.",
    # onboarding
    "ob.step": "שלב {n} מתוך {t}", "ob.next": "המשך", "ob.back": "חזרה", "ob.start": "בואו נתחיל", "ob.finish": "סיום",
    "ob.welcome.lead": "דבר עם המחשב.", "ob.welcome.bold": "Freefall יעשה את השאר.",
    "ob.welcome.body": "אומרים או מקלידים מה צריך, ו-Freefall לוחץ, מקליד ועובר בין אפליקציות בשבילך. אתה רואה כל צעד ויכול לעצור בכל רגע.",
    "ob.welcome.talk": "מדברים או מקלידים", "ob.welcome.stop": "עוצרים בכל רגע", "ob.welcome.approve": "מאשרים לפני שליחה, רכישה או מחיקה",
    "ob.ai.title": "באיזה AI להשתמש?", "ob.ai.claude_sub": "מומלץ · {model}", "ob.ai.key": "מפתח API",
    "ob.ai.key_help": "מפתח מהחשבון שלך אצל הספק; השימוש מחויב על החשבון הזה. המפתח נשמר מוצפן במנהל האישורים של Windows, לא בקובץ, ונשלח רק לספק עצמו.",
    "ob.ai.key_saved": "נשמר",
    "ob.mic.title": "נבדוק שהמיקרופון שומע אותך", "ob.mic.say": "תגיד משהו, למשל ״פתח את הדואר״",
    "ob.mic.heard": "שמעתי אותך", "ob.mic.silent": "עדיין לא שומע כלום", "ob.mic.device": "מיקרופון",
    "ob.mic.lang": "שפת דיבור", "ob.mic.listen": "להמשיך להקשיב בזמן עבודה", "ob.mic.listen_desc": "אפשר לתקן אותו תוך כדי",
    "ob.look.title": "איך זה ייראה ויגיב", "ob.look.hotkey": "קיצור לפתיחה", "ob.look.hotkey_desc": "עובד מכל מקום",
    "ob.look.speed": "מהירות", "ob.look.speed_desc": "מהיר יותר = פחות חשיבה בכל צעד",
    "ob.safe.title": "אתה תמיד בשליטה", "ob.safe.confirm": "לבקש אישור לפני פעולה רגישה",
    "ob.safe.confirm_desc": "שליחה, רכישה, מחיקה או שינוי הגדרות", "ob.safe.pause": "לעצור כשאני לוחץ או מקליד",
    "ob.safe.pause_desc": "סתם תזוזה של העכבר לא עוצרת אותו", "st.return_cursor": "העכבר שלי נשאר שלי", "st.return_cursor_desc": "Freefall מחזיר את הסמן אליך אחרי כל פעולה; הסמן הכחול הוא שלו", "ob.safe.log": "לשמור יומן פעולות",
    "ob.safe.log_desc": "טקסט בלבד, בלי צילומי מסך או הקלטות", "ob.safe.blocked": "אפליקציות ש-Freefall לא יפעיל אף פעם",
    "ob.safe.add": "הוספה", "ob.safe.esc": "Esc עוצר תמיד, מכל מקום.", "ob.safe.add_prompt": "שם קובץ ההפעלה (למשל keepass.exe):",
    "theme.light": "בהיר", "theme.dark": "כהה", "theme.system": "לפי Windows",
    "lang.he": "עברית", "lang.en": "English", "lang.auto": "אוטומטי",
    # settings
    "st.title": "Freefall · הגדרות", "st.general": "כללי", "st.saved_auto": "השינויים נשמרים אוטומטית",
    "st.nav.general": "כללי", "st.nav.ai": "AI ומהירות", "st.nav.voice": "קול", "st.nav.control": "שליטה ובטיחות",
    "st.nav.privacy": "פרטיות", "st.nav.about": "אודות",
    "st.look": "מראה", "st.theme": "ערכת צבעים", "st.ui_lang": "שפת הממשק",
    "st.ai": "AI", "st.provider": "ספק", "st.model": "מודל", "st.key": "מפתח API", "st.key_desc": "נשמר במנהל האישורים של Windows",
    "st.speed": "מהירות ברירת מחדל", "st.speed_desc": "אפשר לשנות גם מתוך הסרגל",
    "st.voice": "קול", "st.recognizer": "זיהוי דיבור", "st.speak": "להקריא תשובות",
    "st.control": "שליטה ובטיחות", "st.max_steps": "מספר צעדים מרבי למשימה", "st.screen": "מסך",
    "st.privacy": "פרטיות", "st.logs": "פתח את תיקיית היומן",
    "st.about": "אודות", "st.version": "גרסה {v}", "st.restart_hotkey": "הקיצור החדש יופעל אחרי הפעלה מחדש.",
    "rec.auto": "אוטומטי", "rec.openai": "OpenAI", "rec.local": "Whisper מקומי", "rec.off": "כבוי",
    "tray.open": "פתח את Freefall", "tray.settings": "הגדרות…", "tray.logs": "תיקיית היומן", "tray.quit": "יציאה",
    "rec.elevenlabs": "ElevenLabs", "st.no_limit": "ללא הגבלה",
    "st.el_key": "מפתח ElevenLabs", "st.el_key_desc": "לזיהוי דיבור ולהקראה בקול טבעי",
    "st.tts_engine": "מנוע הקראה", "st.tts_voice": "קול ההקראה", "st.tts_voice_desc": "מהקולות בחשבון ElevenLabs שלך",
    "tts.auto": "אוטומטי", "tts.windows": "הקול של Windows", "tts.voice_default": "ברירת מחדל",
    "ob.voice.el_key": "מפתח ElevenLabs (לא חובה)", "ob.voice.el_key_desc": "דיבור והקראה איכותיים, גם בעברית",
    "tray.selftest": "בדיקה עצמית", "selftest.title": "Freefall · בדיקה עצמית", "selftest.running": "מריץ בדיקה עצמית…",
    "upd.check": "בדיקת עדכונים", "upd.title": "Freefall · עדכון", "upd.latest": "יש לך את הגרסה האחרונה ({cur}).",
    "upd.available": "יש גרסה חדשה: {new}. הגרסה שלך: {cur}.\nלעדכן עכשיו? Freefall ייסגר, יתעדכן ויפתח מחדש.",
    "upd.tray": "יש עדכון ל-Freefall ({new}). לחץ כאן כדי להתקין.", "upd.downloading": "מוריד את העדכון…",
    "upd.error": "לא הצלחתי לבדוק עדכונים: {e}",
    "upd.private": "המאגר בגיטהאב פרטי, אז כדי להוריד עדכונים צריך טוקן של GitHub עם הרשאת קריאה. אפשר להוסיף אותו בהגדרות ← אודות.",
    "upd.source_behind": "יש {n} שינויים חדשים בגיטהאב. למשוך אותם ולהפעיל מחדש?", "upd.source_done": "עודכן. Freefall נפתח מחדש.",
    "upd.token": "טוקן GitHub לעדכונים", "upd.token_desc": "נדרש רק כי המאגר פרטי; נשמר במנהל האישורים של Windows",
    "upd.auto": "לבדוק עדכונים בהפעלה",
    "confirm.tray_title": "Freefall מחכה לאישור שלך",
}

EN = {
    "placeholder": "What should I do? Speak or type",
    "title.idle": "Freefall", "title.listening": "Listening", "title.thinking": "Thinking", "title.acting": "Working",
    "title.confirming": "Needs your OK", "title.paused": "Paused", "title.done": "Done", "title.error": "Couldn't do it",
    "speed.default": "Default", "speed.fast": "Fast", "speed.fastest": "Fastest",
    "tip.stop": "Stop (Esc)", "tip.mic": "Microphone", "tip.speed": "Speed", "tip.more": "More", "tip.attach": "Attach files", "files.only": "Here are the files",
    "menu.new": "New conversation", "menu.settings": "Settings…", "menu.hide": "Hide",
    "listening.hint": "Keep talking to correct me. Esc to stop.",
    "working.lead": "On it.", "working.steps": "steps",
    "confirm.chip": "Needs your OK", "confirm.lead": "Before I continue:", "confirm.slide": "Slide to approve",
    "confirm.deny": "Not now", "confirm.hint": "You can also say “yes” or “no” · Esc to cancel",
    "paused.lead": "I paused because you used the mouse or keyboard.", "paused.bold": "Pick up where I left off?",
    "paused.resume": "Continue", "paused.new": "New instruction",
    "done.lead": "Done.", "done.new": "New request", "done.close": "Close", "done.sec": "s", "done.steps": "steps",
    "error.chip": "Error", "error.lead": "Something went wrong.", "error.retry": "Try again", "error.close": "Close",
    "cursor.click": "Clicking", "cursor.double_click": "Double-clicking", "cursor.triple_click": "Selecting",
    "cursor.move": "Pointing", "cursor.scroll": "Scrolling", "cursor.drag": "Dragging", "cursor.drop": "Dropping",
    "cursor.draw": "Drawing", "cursor.mouse_down": "Pressing", "cursor.mouse_up": "Releasing",
    "voice.unavailable": "Voice needs an ElevenLabs or OpenAI key, or the local add-on. You can type instead.",
    "voice.mic_error": "Microphone unavailable: {e}",
    "takeover": "You used the mouse or keyboard. Say “continue” or give a new instruction.",
    "ob.step": "Step {n} of {t}", "ob.next": "Continue", "ob.back": "Back", "ob.start": "Get started", "ob.finish": "Finish",
    "ob.welcome.lead": "Talk to your PC.", "ob.welcome.bold": "Freefall does the rest.",
    "ob.welcome.body": "Say or type what you need and Freefall clicks, types and switches apps for you. You see every step and can stop at any moment.",
    "ob.welcome.talk": "Speak or type", "ob.welcome.stop": "Stop any time", "ob.welcome.approve": "Approve before sending, buying or deleting",
    "ob.ai.title": "Which AI should I use?", "ob.ai.claude_sub": "Recommended · {model}", "ob.ai.key": "API key",
    "ob.ai.key_help": "A key from your own account with the provider; usage is billed to that account. Stored encrypted in Windows Credential Manager, never in a file, and sent only to the provider.",
    "ob.ai.key_saved": "Saved",
    "ob.mic.title": "Let's check the microphone hears you", "ob.mic.say": "Say something, like “open my email”",
    "ob.mic.heard": "I hear you", "ob.mic.silent": "Not hearing anything yet", "ob.mic.device": "Microphone",
    "ob.mic.lang": "Spoken language", "ob.mic.listen": "Keep listening while working", "ob.mic.listen_desc": "So you can correct it mid-task",
    "ob.look.title": "How it looks and responds", "ob.look.hotkey": "Shortcut", "ob.look.hotkey_desc": "Works from anywhere",
    "ob.look.speed": "Speed", "ob.look.speed_desc": "Faster = less thinking per step",
    "ob.safe.title": "You're always in control", "ob.safe.confirm": "Ask before consequential actions",
    "ob.safe.confirm_desc": "Sending, buying, deleting or changing settings", "ob.safe.pause": "Pause when I click or type",
    "ob.safe.pause_desc": "Just moving the mouse does not stop it", "st.return_cursor": "Keep my mouse mine", "st.return_cursor_desc": "Freefall gives the cursor back after each action; the blue pointer is its own", "ob.safe.log": "Keep an action log",
    "ob.safe.log_desc": "Text only, no screenshots or recordings", "ob.safe.blocked": "Apps Freefall will never operate",
    "ob.safe.add": "Add", "ob.safe.esc": "Esc always stops it, from anywhere.", "ob.safe.add_prompt": "Executable name (e.g. keepass.exe):",
    "theme.light": "Light", "theme.dark": "Dark", "theme.system": "Match Windows",
    "lang.he": "עברית", "lang.en": "English", "lang.auto": "Auto",
    "st.title": "Freefall · Settings", "st.general": "General", "st.saved_auto": "Changes are saved automatically",
    "st.nav.general": "General", "st.nav.ai": "AI & speed", "st.nav.voice": "Voice", "st.nav.control": "Control & safety",
    "st.nav.privacy": "Privacy", "st.nav.about": "About",
    "st.look": "Appearance", "st.theme": "Theme", "st.ui_lang": "Interface language",
    "st.ai": "AI", "st.provider": "Provider", "st.model": "Model", "st.key": "API key", "st.key_desc": "Stored in Windows Credential Manager",
    "st.speed": "Default speed", "st.speed_desc": "You can also change it from the bar",
    "st.voice": "Voice", "st.recognizer": "Speech recognition", "st.speak": "Read replies aloud",
    "st.control": "Control & safety", "st.max_steps": "Max steps per task", "st.screen": "Screen",
    "st.privacy": "Privacy", "st.logs": "Open log folder",
    "st.about": "About", "st.version": "Version {v}", "st.restart_hotkey": "The new shortcut takes effect after a restart.",
    "rec.auto": "Automatic", "rec.openai": "OpenAI", "rec.local": "Local Whisper", "rec.off": "Off",
    "tray.open": "Open Freefall", "tray.settings": "Settings…", "tray.logs": "Log folder", "tray.quit": "Quit",
    "rec.elevenlabs": "ElevenLabs", "st.no_limit": "No limit",
    "st.el_key": "ElevenLabs key", "st.el_key_desc": "For speech recognition and natural-sounding replies",
    "st.tts_engine": "Reading engine", "st.tts_voice": "Reading voice", "st.tts_voice_desc": "From the voices in your ElevenLabs account",
    "tts.auto": "Automatic", "tts.windows": "Windows voice", "tts.voice_default": "Default",
    "ob.voice.el_key": "ElevenLabs key (optional)", "ob.voice.el_key_desc": "High-quality speech and reading, Hebrew included",
    "tray.selftest": "Self-test", "selftest.title": "Freefall · Self-test", "selftest.running": "Running the self-test…",
    "upd.check": "Check for updates", "upd.title": "Freefall · Update", "upd.latest": "You have the latest version ({cur}).",
    "upd.available": "A new version is available: {new}. You have {cur}.\nUpdate now? Freefall will close, update and reopen.",
    "upd.tray": "A Freefall update is available ({new}). Click here to install it.", "upd.downloading": "Downloading the update…",
    "upd.error": "Could not check for updates: {e}",
    "upd.private": "The GitHub repository is private, so downloading updates needs a GitHub token with read access. Add it in Settings → About.",
    "upd.source_behind": "There are {n} new changes on GitHub. Pull them and restart?", "upd.source_done": "Updated. Freefall is restarting.",
    "upd.token": "GitHub token for updates", "upd.token_desc": "Needed only because the repository is private; kept in Windows Credential Manager",
    "upd.auto": "Check for updates at startup",
    "confirm.tray_title": "Freefall needs your OK",
}

_lang = "he"


def set_language(lang: str) -> None:
    global _lang
    _lang = "en" if lang == "en" else "he"


def language() -> str:
    return _lang


def direction() -> Qt.LayoutDirection:
    return Qt.RightToLeft if _lang == "he" else Qt.LeftToRight


def tr(key: str, **kw) -> str:
    table = HE if _lang == "he" else EN
    s = table.get(key) or EN.get(key) or key
    return s.format(**kw) if kw else s
