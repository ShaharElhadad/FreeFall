"""Check FreeFall's typing on this Windows computer, in Notepad, with no AI model.

    python packaging/typing_check.py

Opens a new Notepad tab, types a few lines (English after spaces, Hebrew, mixed, emoji)
the way FreeFall's agents do, reads each back through the clipboard and says
whether it came out exactly. It takes about a minute; leave the mouse and keyboard
alone meanwhile. At the end it empties its own tab and closes it (Ctrl+W), and puts your
clipboard back. Your other Notepad tabs and windows are not touched.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

LINES = [
    "FreeFall was here",
    "The quick brown fox jumps over the lazy dog. 123!",
    "שלום עולם, מה שלומך היום?",
    "Mixed עברית and English 2026, with (punctuation).",
    "Emoji 😀 and symbols @#%&*",
]


def main() -> int:
    if sys.platform != "win32":
        print("This check is for Windows.")
        return 2
    import win32clipboard

    from freefall import winutil
    from freefall.actions import Action, parse_combo
    from freefall.executor import Executor
    from freefall.screen import ScreenCapturer
    from freefall.speed import get_speed
    from freefall.winput import WindowsInputDriver

    user32 = ctypes.windll.user32

    def layout() -> str:
        hwnd = user32.GetForegroundWindow()
        hkl = user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(hwnd, None)) & 0xFFFF
        return {0x040D: "Hebrew", 0x0409: "English (US)", 0x0809: "English (UK)"}.get(hkl, hex(hkl))

    def clip_get() -> str:
        for _ in range(20):
            try:
                win32clipboard.OpenClipboard()
                break
            except Exception:
                time.sleep(0.05)
        try:
            return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
        except Exception:
            return ""
        finally:
            win32clipboard.CloseClipboard()

    d = WindowsInputDriver()
    ex = Executor(d, ScreenCapturer(1))  # the same typing path FreeFall's agents use
    ex.speed = get_speed("fast")
    saved = d.clipboard_get()
    print("Opening Notepad. Leave the mouse and keyboard alone for about a minute.")
    subprocess.Popen(["notepad.exe"])
    deadline = time.time() + 15
    while time.time() < deadline:
        fg = winutil.foreground()
        if fg.process == "notepad.exe":
            break
        time.sleep(0.2)
    else:
        print("Notepad did not come to the front.")
        return 1
    time.sleep(1.0)
    print(f"Keyboard layout in Notepad: {layout()}\n")

    def keys(combo: str) -> None:
        d.press_combo(*parse_combo(combo))

    ok_all = True
    readable = ex.ui_available and ex.inspector.focused_text() is not None
    print("Notepad shows FreeFall its text (each letter can be checked):", "yes" if readable else "no")
    for style, title in (("type", "Letter by letter"), ("paste", "Paste at once")):
        ex.typing_style = style
        print(f"\n{title}:")
        for line in LINES:
            keys("ctrl+a")
            keys("delete")
            time.sleep(0.2)
            t0 = time.perf_counter()
            r = ex.run(Action("type", text=line))
            took = time.perf_counter() - t0
            if not r.ok:
                print("    the type action failed:", r.text)
            time.sleep(0.4)
            keys("ctrl+a")
            keys("ctrl+c")
            time.sleep(0.4)
            got = clip_get().replace("\r\n", "\n")
            ok = got == line
            ok_all &= ok
            print(f"{'OK  ' if ok else 'FAIL'} {took * 1000:5.0f} ms  {line!r}" + ("" if ok else f"\n           came out: {got!r}"))

    # leave nothing behind: empty this tab and close it (an empty, unsaved tab closes without asking)
    if winutil.foreground().process == "notepad.exe":
        keys("ctrl+a")
        keys("delete")
        time.sleep(0.2)
        keys("ctrl+w")
    if saved is not None:
        d.clipboard_set(saved)
    print("\nAll lines came out exactly." if ok_all else "\nSome lines came out wrong (see above).")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
