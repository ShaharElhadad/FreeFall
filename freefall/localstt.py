"""Local speech recognition with faster-whisper (MIT; Whisper models MIT): no keys, no cloud.

The model is downloaded once on first use into FreeFall's folder and kept in
memory, shared by the voice bar, the live preview and the MCP tools. On a
computer with an NVIDIA GPU it runs there; otherwise on the CPU (int8).
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

import numpy as np

DEFAULT_MODEL = "large-v3-turbo"  # all of FreeFall's languages, Hebrew and Arabic included
MODEL_SIZES_MB = {"tiny": 75, "base": 145, "small": 480, "medium": 1500, "large-v3": 3100,
                  "large-v3-turbo": 1600, "turbo": 1600}

_lock = threading.Lock()
_models: dict[str, object] = {}


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def models_dir():
    from .config import app_dir

    path = app_dir() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def is_downloaded(name: str) -> bool:
    try:
        from faster_whisper.utils import download_model

        download_model(name, local_files_only=True, cache_dir=str(models_dir()))
        return True
    except Exception:
        return False


def load(name: str = DEFAULT_MODEL, on_status: Callable[[str], None] = lambda s: None):
    """The model, loaded once (downloading it the first time)."""
    with _lock:
        model = _models.get(name)
        if model is not None:
            return model
        from faster_whisper import WhisperModel

        if not is_downloaded(name):
            size = MODEL_SIZES_MB.get(name)
            on_status(f"Downloading the speech model {name}" + (f" (about {size} MB)" if size else "") + ", once…")
        t0 = time.monotonic()
        try:
            model = WhisperModel(name, device="auto", compute_type="int8_float16", download_root=str(models_dir()))
        except (ValueError, RuntimeError):  # no GPU half precision: plain int8 on the CPU
            model = WhisperModel(name, device="cpu", compute_type="int8", download_root=str(models_dir()))
        on_status(f"Speech model ready ({time.monotonic() - t0:.0f}s).")
        _models[name] = model
        return model


def transcribe_pcm(pcm: np.ndarray, language: str = "", name: str = DEFAULT_MODEL, fast: bool = False) -> str:
    """16 kHz int16 audio -> text. `fast` (for live previews) decodes greedily."""
    model = load(name)
    audio = pcm.astype(np.float32) / 32768.0
    segments, _info = model.transcribe(
        audio, language=language or None, vad_filter=not fast, beam_size=1 if fast else 5,
        condition_on_previous_text=False, without_timestamps=True)
    return " ".join(s.text.strip() for s in segments).strip()


def decode(path: str, rate: int = 16000) -> np.ndarray:
    """Any audio or video file -> mono float32 at `rate` (PyAV; works with every PyAV version)."""
    import av

    chunks = []
    with av.open(path) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("the file has no audio")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):  # flush
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def transcribe_path(path: str, language: str = "", name: str = DEFAULT_MODEL):
    """A recording -> (segments with start, end, text; detected language)."""
    model = load(name)
    segments, info = model.transcribe(decode(path), language=language or None, vad_filter=True,
                                      condition_on_previous_text=False)
    return list(segments), getattr(info, "language", "") or ""
