"""Read replies aloud with the built-in Windows speech engine (SAPI)."""

from __future__ import annotations

import queue
import sys
import threading
from typing import Callable

SVSF_ASYNC = 1
SVSF_PURGE = 2


class Speaker:
    def __init__(self, on_busy: Callable[[bool], None] = lambda b: None):
        self.on_busy = on_busy
        self._q: "queue.Queue[str | None]" = queue.Queue()
        self._voice = None
        self._stop = threading.Event()
        self.available = sys.platform == "win32"
        if self.available:
            threading.Thread(target=self._loop, name="freefall-tts", daemon=True).start()

    def say(self, text: str) -> None:
        if self.available and text.strip():
            self._q.put(text)

    def stop(self) -> None:
        """Cut off the current reply (the COM object is only touched on its own thread)."""
        self._stop.set()

    def _pick_voice(self, text: str) -> None:
        """Use a Hebrew voice for Hebrew text when one is installed."""
        hebrew = any("֐" <= ch <= "׿" for ch in text)
        try:
            for token in self._voice.GetVoices():
                lang = (token.GetAttribute("Language") or "").lower()
                if hebrew and "40d" in lang.split(";"):  # 0x40D = Hebrew LCID
                    self._voice.Voice = token
                    return
        except Exception:
            pass

    def _loop(self) -> None:  # pragma: no cover - Windows only
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            self._voice = win32com.client.Dispatch("SAPI.SpVoice")
            default = self._voice.Voice
        except Exception:
            self.available = False
            return
        while True:
            text = self._q.get()
            if text is None:
                return
            self._voice.Voice = default
            self._pick_voice(text)
            self._stop.clear()
            self.on_busy(True)
            try:
                self._voice.Speak(text, SVSF_ASYNC)
                while not self._voice.WaitUntilDone(100):
                    if self._stop.is_set():
                        self._voice.Speak("", SVSF_ASYNC | SVSF_PURGE)
                        break
            except Exception:
                pass
            finally:
                self.on_busy(False)
