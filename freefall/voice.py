"""Microphone capture, voice-activity detection and transcription.

The listener runs continuously while voice is active, so the user can speak a
new instruction - or a correction - at any time, including while the agent is
working. Audio stays in memory and is never written to disk.
"""

from __future__ import annotations

import io
import threading
import wave
from abc import ABC, abstractmethod
from typing import Callable, Optional

import numpy as np

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000


def to_wav(pcm: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.astype(np.int16).tobytes())
    return buf.getvalue()


class Segmenter:
    """Energy-based voice activity detector with an adaptive noise floor.

    Feed 30 ms int16 frames; returns a finished utterance (int16 array) when
    speech is followed by enough silence.
    """

    def __init__(self, silence_ms: int = 500, min_speech_ms: int = 250, max_ms: int = 30000,
                 preroll_ms: int = 300, sensitivity: float = 3.0):
        self.silence_frames = silence_ms // FRAME_MS
        self.min_speech_frames = min_speech_ms // FRAME_MS
        self.max_frames = max_ms // FRAME_MS
        self.preroll = preroll_ms // FRAME_MS
        self.sensitivity = sensitivity
        self.noise = 120.0  # running RMS estimate of the background
        self.reset()

    def reset(self) -> None:
        self._buf: list[np.ndarray] = []
        self._ring: list[np.ndarray] = []
        self._speech = 0
        self._silence = 0
        self._active = False

    @staticmethod
    def rms(frame: np.ndarray) -> float:
        f = frame.astype(np.float32)
        return float(np.sqrt(np.mean(f * f))) if f.size else 0.0

    @property
    def threshold(self) -> float:
        return max(self.noise * self.sensitivity, 300.0)

    def feed(self, frame: np.ndarray) -> Optional[np.ndarray]:
        level = self.rms(frame)
        loud = level > self.threshold
        if not self._active:
            # adapt the noise floor only while nobody is talking
            self.noise = 0.95 * self.noise + 0.05 * min(level, self.noise * 4 + 50)
            self._ring.append(frame)
            if len(self._ring) > self.preroll:
                self._ring.pop(0)
            if loud:
                self._active = True
                self._buf = list(self._ring)
                self._speech = 1
                self._silence = 0
            return None
        self._buf.append(frame)
        if loud:
            self._speech += 1
            self._silence = 0
        else:
            self._silence += 1
        done = self._silence >= self.silence_frames or len(self._buf) >= self.max_frames
        if not done:
            return None
        enough = self._speech >= self.min_speech_frames
        audio = np.concatenate(self._buf) if enough else None
        self.reset()
        return audio


# --------------------------------------------------------------- transcription


class Transcriber(ABC):
    name = "transcriber"

    @abstractmethod
    def transcribe(self, pcm: np.ndarray, language: str = "") -> str: ...


class OpenAITranscriber(Transcriber):
    name = "OpenAI"

    def __init__(self, model: str, api_key: Optional[str] = None):
        import openai

        self.client = openai.OpenAI(api_key=api_key) if api_key else openai.OpenAI()
        self.model = model

    def transcribe(self, pcm, language=""):
        kw = {"model": self.model, "file": ("speech.wav", to_wav(pcm), "audio/wav")}
        if language:
            kw["language"] = language
        result = self.client.audio.transcriptions.create(**kw)
        return (getattr(result, "text", None) or str(result)).strip()


class ElevenLabsTranscriber(Transcriber):
    """ElevenLabs speech-to-text (Scribe)."""

    name = "ElevenLabs"

    def __init__(self, api_key: str, model: str = ""):
        from .elevenlabs import ElevenLabs

        self.client = ElevenLabs(api_key)
        self.model = model

    def transcribe(self, pcm, language=""):
        return self.client.transcribe(to_wav(pcm), language=language, model=self.model)


class LocalWhisperTranscriber(Transcriber):
    """On this computer with faster-whisper: no key, no cloud (see localstt)."""

    name = "Local Whisper"
    live = True  # cheap enough to show the words while the user is still speaking

    def __init__(self, model_size: str = ""):
        from . import localstt

        if not localstt.available():
            raise RuntimeError("local speech recognition is not installed (faster-whisper)")
        self.model = model_size or localstt.DEFAULT_MODEL

    def transcribe(self, pcm, language=""):
        from . import localstt

        return localstt.transcribe_pcm(pcm, language, self.model, fast=True)  # greedy: a command, not a recording

    def preview(self, pcm, language=""):
        from . import localstt

        return localstt.transcribe_pcm(pcm, language, self.model, fast=True)


def make_transcriber(kind: str, *, openai_key: Optional[str], openai_model: str,
                     local_model: str, elevenlabs_key: Optional[str] = None,
                     elevenlabs_model: str = "") -> Optional[Transcriber]:
    """auto: local Whisper (no key, no cloud) first; ElevenLabs or OpenAI only when the
    local engine is missing and a key is set, or when chosen in settings."""
    if kind == "off":
        return None
    if kind in ("local", "auto"):
        try:
            return LocalWhisperTranscriber(local_model)
        except Exception:
            if kind == "local":
                raise
    if kind in ("elevenlabs", "auto") and elevenlabs_key:
        try:
            return ElevenLabsTranscriber(elevenlabs_key, elevenlabs_model)
        except Exception:
            if kind == "elevenlabs":
                raise
    if kind in ("openai", "auto") and openai_key:
        try:
            return OpenAITranscriber(openai_model, openai_key)
        except Exception:
            if kind == "openai":
                raise
    return None


# Whisper-family models sometimes "hear" these in near-silence.
_HALLUCINATIONS = {
    "", "you", "thank you.", "thank you", "thanks for watching!", "thanks for watching.",
    ".", "bye.", "תודה.", "תודה רבה.",
}


def is_noise(text: str) -> bool:
    return text.strip().lower() in _HALLUCINATIONS


# --------------------------------------------------------------- live listener


class VoiceListener:
    """Streams the default microphone through the segmenter and transcriber.

    Callbacks run on background threads.
    """

    def __init__(self, transcriber: Transcriber, on_text: Callable[[str], None],
                 on_level: Callable[[float], None] = lambda v: None,
                 on_speaking: Callable[[bool], None] = lambda b: None,
                 on_error: Callable[[str], None] = lambda s: None, language: str = "",
                 on_partial: Callable[[str], None] = lambda s: None, preview_every: float = 1.0):
        self.transcriber = transcriber
        self.on_partial = on_partial
        self.preview_every = preview_every
        self._preview_busy = False
        self._last_preview = 0.0
        self.on_text = on_text
        self.on_level = on_level
        self.on_speaking = on_speaking
        self.on_error = on_error
        self.language = language
        self.seg = Segmenter()
        self._stream = None
        self._muted = False
        self._was_active = False
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        if self._stream is not None:
            return
        import sounddevice as sd

        self.seg.reset()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16",
            blocksize=FRAME_SAMPLES, callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> None:
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self.seg.reset()

    def mute(self, muted: bool) -> None:
        """Ignore the mic (e.g. while replies are read aloud)."""
        self._muted = muted
        if muted:
            self.seg.reset()

    def _callback(self, indata, frames, time_info, status) -> None:
        if self._muted:
            return
        frame = indata[:, 0].copy()
        level = Segmenter.rms(frame)
        self.on_level(min(level / 4000.0, 1.0))
        with self._lock:
            utterance = self.seg.feed(frame)
            active = self.seg._active
        if active != self._was_active:
            self._was_active = active
            self.on_speaking(active)
        if utterance is not None:
            threading.Thread(target=self._transcribe, args=(utterance,), daemon=True).start()
        elif active:
            self._maybe_preview()

    def _maybe_preview(self) -> None:
        """While the user speaks, show what was understood so far (engines that are cheap to run)."""
        import time

        preview = getattr(self.transcriber, "preview", None)
        now = time.monotonic()
        if preview is None or self._preview_busy or now - self._last_preview < self.preview_every:
            return
        with self._lock:
            if not self.seg._buf:
                return
            pcm = np.concatenate(self.seg._buf)
        if pcm.size < SAMPLE_RATE // 2:
            return
        self._preview_busy = True
        self._last_preview = now

        def run():
            t0 = time.monotonic()
            try:
                text = preview(pcm, self.language)
                if text and not is_noise(text) and self.seg._active:
                    self.on_partial(text)
            except Exception:
                pass
            finally:
                # a slow computer previews less often, never piling up work
                self.preview_every = max(1.0, (time.monotonic() - t0) * 2)
                self._preview_busy = False

        threading.Thread(target=run, daemon=True).start()

    def _transcribe(self, pcm: np.ndarray) -> None:
        try:
            text = self.transcriber.transcribe(pcm, self.language)
        except Exception as e:
            self.on_error(f"Transcription failed: {e}")
            return
        if not is_noise(text):
            self.on_text(text)
