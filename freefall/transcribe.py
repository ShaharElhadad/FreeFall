"""Transcription for agents: recordings (files) and the microphone (one utterance).

Engines, first available wins: ElevenLabs Scribe (speakers and timestamps),
OpenAI, then local Whisper (offline, optional). Keys come from FreeFall's
settings (Windows Credential Manager). Audio is never written to disk.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

from .config import Settings, get_api_key
from .voice import FRAME_SAMPLES, SAMPLE_RATE, Segmenter, is_noise, make_transcriber, to_wav

MEDIA_EXT = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".webm", ".mp4",
             ".mov", ".mkv", ".avi", ".wmv", ".amr", ".3gp", ".aiff", ".aif", ".mpeg", ".mpga"}
OPENAI_MAX_BYTES = 25 * 1024 * 1024


class TranscribeError(Exception):
    pass


@dataclass
class Segment:
    start: float
    end: float
    text: str
    speaker: str = ""


@dataclass
class Transcript:
    text: str
    engine: str
    segments: list[Segment] = field(default_factory=list)
    language: str = ""

    def render(self, timestamps: bool, speakers: bool) -> str:
        if not (timestamps or speakers) or not self.segments:
            return self.text
        names: dict[str, str] = {}
        lines = []
        for seg in self.segments:
            parts = []
            if timestamps:
                parts.append(f"[{_clock(seg.start)}]")
            if speakers and seg.speaker:
                names.setdefault(seg.speaker, f"Speaker {len(names) + 1}")
                parts.append(names[seg.speaker] + ":")
            parts.append(seg.text)
            lines.append(" ".join(parts))
        return "\n".join(lines)


def _clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def segments_from_words(words: list[dict], pause: float = 1.2) -> list[Segment]:
    """Group Scribe's words into lines: a new line when the speaker changes or after a pause."""
    out: list[Segment] = []
    cur: Optional[Segment] = None
    for w in words:
        if w.get("type") not in (None, "word", "spacing"):
            continue
        text = w.get("text", "")
        start, end = float(w.get("start") or 0), float(w.get("end") or 0)
        spk = str(w.get("speaker_id") or "")
        if w.get("type") == "spacing":
            if cur is not None:
                cur.text += text
            continue
        if cur is None or spk != cur.speaker or start - cur.end > pause:
            if cur is not None:
                cur.text = " ".join(cur.text.split())
                out.append(cur)
            cur = Segment(start, end, text, spk)
        else:
            cur.text += text if (cur.text.endswith(" ") or text.startswith(" ")) else " " + text
            cur.end = end
    if cur is not None:
        cur.text = " ".join(cur.text.split())
        out.append(cur)
    return out


def available_engines(settings: Settings, keys: Callable[[str], Optional[str]] = get_api_key) -> list[str]:
    out = []
    if keys("elevenlabs"):
        out.append("elevenlabs")
    if keys("openai"):
        out.append("openai")
    try:
        import faster_whisper  # noqa: F401

        out.append("local")
    except ImportError:
        pass
    return out


NO_ENGINE = ("No transcription engine is set up. In FreeFall's settings (Voice), add an ElevenLabs or "
             "OpenAI key, or install local Whisper (pip install faster-whisper).")


def transcribe_file(path: str, language: str = "", speakers: bool = False, timestamps: bool = False,
                    settings: Optional[Settings] = None, keys: Callable[[str], Optional[str]] = get_api_key,
                    elevenlabs_factory=None, openai_factory=None) -> Transcript:
    """Transcribe a recording (audio or video)."""
    settings = settings or Settings.load()
    path = os.path.expandvars(os.path.expanduser(path.strip().strip('"')))
    if not os.path.isfile(path):
        raise TranscribeError(f"File not found: {path}")
    ext = os.path.splitext(path)[1].lower()
    if ext not in MEDIA_EXT:
        raise TranscribeError(f"{ext or 'This file'} is not an audio or video format I know "
                              f"({', '.join(sorted(MEDIA_EXT))}).")
    engines = available_engines(settings, keys)
    if not engines:
        raise TranscribeError(NO_ENGINE)
    errors = []
    for engine in engines:
        try:
            if engine == "elevenlabs":
                from .elevenlabs import ElevenLabs

                client = (elevenlabs_factory or ElevenLabs)(keys("elevenlabs"))
                data = client.transcribe_file(path, language, settings.elevenlabs_stt_model,
                                              diarize=speakers, timestamps=timestamps)
                segs = segments_from_words(data.get("words") or []) if (speakers or timestamps) else []
                return Transcript(str(data.get("text", "")).strip(), "ElevenLabs", segs,
                                  str(data.get("language_code") or ""))
            if engine == "openai":
                if os.path.getsize(path) > OPENAI_MAX_BYTES:
                    errors.append("OpenAI: the file is over 25 MB")
                    continue
                if openai_factory:
                    client = openai_factory(keys("openai"))
                else:
                    import openai

                    client = openai.OpenAI(api_key=keys("openai"))
                kw = {"model": settings.transcription_model}
                if language:
                    kw["language"] = language
                with open(path, "rb") as f:
                    r = client.audio.transcriptions.create(file=f, **kw)
                return Transcript((getattr(r, "text", None) or str(r)).strip(), "OpenAI")
            if engine == "local":
                from faster_whisper import WhisperModel

                model = WhisperModel(settings.local_whisper_model, device="auto", compute_type="int8")
                segs_it, info = model.transcribe(path, language=language or None, vad_filter=True)
                segs = [Segment(s.start, s.end, s.text.strip()) for s in segs_it]
                return Transcript(" ".join(s.text for s in segs).strip(), "local Whisper", segs,
                                  getattr(info, "language", "") or "")
        except Exception as e:  # try the next engine
            errors.append(f"{engine}: {e}")
    raise TranscribeError("Transcription failed: " + "; ".join(errors))


# ---------------------------------------------------------------- microphone


def record_utterance(max_seconds: float = 60.0, wait_seconds: float = 15.0,
                     on_level: Callable[[float], None] = lambda v: None,
                     should_stop: Callable[[], bool] = lambda: False,
                     frames: Optional[Callable[[], Optional[np.ndarray]]] = None) -> Optional[np.ndarray]:
    """Record from the microphone until the user finishes speaking (a pause), up to
    max_seconds. None when nobody spoke within wait_seconds. `frames` replaces the
    microphone in tests: it returns 30 ms int16 frames (None to end)."""
    seg = Segmenter(silence_ms=900, max_ms=int(max_seconds * 1000))
    stream = None
    if frames is None:
        import queue

        import sounddevice as sd

        q: "queue.Queue[np.ndarray]" = queue.Queue()
        stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME_SAMPLES,
                                callback=lambda indata, n, t, status: q.put(indata[:, 0].copy()))
        stream.start()

        def frames():
            try:
                return q.get(timeout=1.0)
            except Exception:
                return np.zeros(FRAME_SAMPLES, dtype=np.int16)
    t0 = time.monotonic()
    try:
        while not should_stop():
            frame = frames()
            if frame is None:
                break
            on_level(min(Segmenter.rms(frame) / 3000.0, 1.0))
            done = seg.feed(frame)
            if done is not None:
                return done
            if not seg._active and time.monotonic() - t0 > wait_seconds:
                return None
            if time.monotonic() - t0 > max_seconds + wait_seconds:
                break
        if seg._buf:
            return np.concatenate(seg._buf)
        return None
    finally:
        if stream is not None:
            stream.stop()
            stream.close()


def listen(language: str = "", max_seconds: float = 60.0, wait_seconds: float = 15.0,
           settings: Optional[Settings] = None, keys: Callable[[str], Optional[str]] = get_api_key,
           on_level: Callable[[float], None] = lambda v: None, should_stop: Callable[[], bool] = lambda: False,
           frames=None, transcriber=None) -> str:
    """What the user says into the microphone, as text ("" if they said nothing)."""
    settings = settings or Settings.load()
    if transcriber is None:
        transcriber = make_transcriber(
            settings.transcriber if settings.transcriber != "off" else "auto",
            openai_key=keys("openai"), openai_model=settings.transcription_model,
            local_model=settings.local_whisper_model, elevenlabs_key=keys("elevenlabs"),
            elevenlabs_model=settings.elevenlabs_stt_model)
        if transcriber is None:
            raise TranscribeError(NO_ENGINE)
    pcm = record_utterance(max_seconds, wait_seconds, on_level, should_stop, frames)
    if pcm is None or pcm.size < SAMPLE_RATE // 4:
        return ""
    text = transcriber.transcribe(pcm, language=language or settings.language).strip()
    return "" if is_noise(text) else text


__all__ = ["Transcript", "Segment", "TranscribeError", "transcribe_file", "listen", "record_utterance",
           "segments_from_words", "available_engines", "to_wav"]
