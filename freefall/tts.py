"""Read replies aloud: ElevenLabs voices, or the built-in Windows voice (SAPI)."""

from __future__ import annotations

import queue
import sys
import threading
from typing import Callable, Optional

SVSF_ASYNC = 1
SVSF_PURGE = 2


class Speaker:
    """Speaks on a background thread. `engine`: "elevenlabs" or "windows".

    With ElevenLabs, any failure (no key, quota, network) falls back to the
    Windows voice so a reply is never silently lost.
    """

    def __init__(self, on_busy: Callable[[bool], None] = lambda b: None, *,
                 engine: str = "windows", elevenlabs_key: Optional[str] = None,
                 voice_id: str = "", model: str = "", language: str = "",
                 on_error: Callable[[str], None] = lambda s: None):
        self.on_busy = on_busy
        self.on_error = on_error
        self._q: "queue.Queue[str | None]" = queue.Queue()
        self._stop = threading.Event()
        self._voice = None
        self.configure(engine=engine, elevenlabs_key=elevenlabs_key, voice_id=voice_id, model=model, language=language)
        self.available = sys.platform == "win32" or self.engine == "elevenlabs"
        threading.Thread(target=self._loop, name="freefall-tts", daemon=True).start()

    def configure(self, *, engine: str, elevenlabs_key: Optional[str], voice_id: str = "", model: str = "",
                  language: str = "") -> None:
        self.engine = "elevenlabs" if engine == "elevenlabs" and elevenlabs_key else "windows"
        self._el_key, self._voice_id, self._model, self._language = elevenlabs_key, voice_id, model, language
        self._el = None
        if self.engine == "elevenlabs":
            self.available = True

    def say(self, text: str) -> None:
        if text.strip():
            self._q.put(text)

    def stop(self) -> None:
        """Cut off the current reply."""
        self._stop.set()
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    # ------------------------------------------------------------- engines

    def _elevenlabs(self, text: str) -> bool:
        try:
            import sounddevice as sd

            from .elevenlabs import PCM_RATE, ElevenLabs, default_voice

            if self._el is None:
                self._el = ElevenLabs(self._el_key or "")
                if not self._voice_id:
                    v = default_voice(self._el.voices())
                    self._voice_id = v.voice_id if v else ""
            hebrew = any("֐" <= ch <= "׿" for ch in text)
            pcm = self._el.synthesize(text, self._voice_id, self._model, self._language or ("he" if hebrew else ""))
            if self._stop.is_set() or pcm.size == 0:
                return True
            sd.play(pcm, PCM_RATE)
            sd.wait()
            return True
        except Exception as e:
            self.on_error(f"ElevenLabs: {e}")
            return False

    def _windows_init(self) -> bool:  # pragma: no cover - Windows only
        if self._voice is not None:
            return True
        if sys.platform != "win32":
            return False
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            self._voice = win32com.client.Dispatch("SAPI.SpVoice")
            self._default_voice = self._voice.Voice
            return True
        except Exception:
            return False

    def _windows(self, text: str) -> None:  # pragma: no cover - Windows only
        if not self._windows_init():
            return
        self._voice.Voice = self._default_voice
        hebrew = any("֐" <= ch <= "׿" for ch in text)
        if hebrew:
            try:
                for token in self._voice.GetVoices():
                    if "40d" in (token.GetAttribute("Language") or "").lower().split(";"):  # 0x40D = Hebrew
                        self._voice.Voice = token
                        break
            except Exception:
                pass
        try:
            self._voice.Speak(text, SVSF_ASYNC)
            while not self._voice.WaitUntilDone(100):
                if self._stop.is_set():
                    self._voice.Speak("", SVSF_ASYNC | SVSF_PURGE)
                    break
        except Exception:
            pass

    def _loop(self) -> None:
        while True:
            text = self._q.get()
            if text is None:
                return
            self._stop.clear()
            self.on_busy(True)
            try:
                if not (self.engine == "elevenlabs" and self._elevenlabs(text)):
                    self._windows(text)
            finally:
                self.on_busy(False)
