"""Minimal ElevenLabs client: speech-to-text, text-to-speech and the voice list.

Endpoints and fields follow the official ElevenLabs Python SDK:
  POST /v1/speech-to-text            multipart: file, model_id, language_code
  POST /v1/text-to-speech/{voice}    json: text, model_id, language_code; query: output_format
  GET  /v1/voices
Auth: the `xi-api-key` header.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import httpx
import numpy as np

BASE_URL = "https://api.elevenlabs.io"
STT_MODELS = ("scribe_v3", "scribe_v2")  # newest first; fall back if the account lacks one
TTS_MODELS = ("eleven_v3", "eleven_multilingual_v2")
PCM_RATE = 22050


class ElevenLabsError(Exception):
    pass


@dataclass
class VoiceInfo:
    voice_id: str
    name: str
    category: str = ""


class ElevenLabs:
    def __init__(self, api_key: str, base_url: str = BASE_URL, timeout: float = 30.0,
                 transport: Optional[httpx.BaseTransport] = None):
        if not api_key:
            raise ElevenLabsError("ElevenLabs API key is missing")
        self._http = httpx.Client(
            base_url=base_url, timeout=timeout, transport=transport,
            headers={"xi-api-key": api_key, "User-Agent": "freefall"},
        )

    def close(self) -> None:
        self._http.close()

    @staticmethod
    def _model_rejected(r: httpx.Response) -> bool:
        return r.status_code in (400, 403, 404, 422) and "model" in r.text.lower()

    def _raise(self, r: httpx.Response, what: str) -> None:
        if r.status_code == 401:
            raise ElevenLabsError("ElevenLabs rejected the API key")
        if r.status_code == 429:
            raise ElevenLabsError("ElevenLabs rate limit or quota reached")
        detail = r.text[:200]
        raise ElevenLabsError(f"ElevenLabs {what} failed ({r.status_code}): {detail}")

    # ----------------------------------------------------------- speech-to-text

    def transcribe(self, wav: bytes, language: str = "", model: str = "") -> str:
        models = [model] if model else []
        models += [m for m in STT_MODELS if m not in models]
        last: Optional[httpx.Response] = None
        for m in models:
            data = {"model_id": m, "tag_audio_events": "false"}
            if language:
                data["language_code"] = language
            r = self._http.post("/v1/speech-to-text", data=data, files={"file": ("speech.wav", wav, "audio/wav")})
            if r.status_code == 200:
                return str(r.json().get("text", "")).strip()
            last = r
            if not self._model_rejected(r):
                break
        assert last is not None
        self._raise(last, "transcription")
        return ""

    def transcribe_file(self, path: str, language: str = "", model: str = "", diarize: bool = False,
                        timestamps: bool = False) -> dict:
        """A recording (audio or video file) -> the Scribe response: text, and with
        timestamps/diarize the words with start, end and speaker_id."""
        models = [model] if model else []
        models += [m for m in STT_MODELS if m not in models]
        last: Optional[httpx.Response] = None
        import os

        name = os.path.basename(path)
        for m in models:
            data = {"model_id": m, "tag_audio_events": "false", "diarize": "true" if diarize else "false",
                    "timestamps_granularity": "word" if (timestamps or diarize) else "none"}
            if language:
                data["language_code"] = language
            with open(path, "rb") as f:
                r = self._http.post("/v1/speech-to-text", data=data, files={"file": (name, f)},
                                    timeout=httpx.Timeout(900.0, connect=30.0))
            if r.status_code == 200:
                return r.json()
            last = r
            if not self._model_rejected(r):
                break
        assert last is not None
        self._raise(last, "transcription")
        return {}

    # ----------------------------------------------------------- text-to-speech

    def synthesize(self, text: str, voice_id: str, model: str = "", language: str = "") -> np.ndarray:
        """Returns mono int16 PCM at PCM_RATE."""
        if not voice_id:
            raise ElevenLabsError("No ElevenLabs voice selected")
        models = [model] if model else []
        models += [m for m in TTS_MODELS if m not in models]
        last: Optional[httpx.Response] = None
        for m in models:
            body = {"text": text, "model_id": m}
            if language:
                body["language_code"] = language
            r = self._http.post(f"/v1/text-to-speech/{voice_id}", params={"output_format": f"pcm_{PCM_RATE}"}, json=body)
            if r.status_code == 200:
                return np.frombuffer(r.content, dtype="<i2").copy()
            last = r
            if not self._model_rejected(r):
                break
        assert last is not None
        self._raise(last, "speech")
        return np.zeros(0, dtype=np.int16)

    # ----------------------------------------------------------------- voices

    def voices(self) -> list[VoiceInfo]:
        r = self._http.get("/v1/voices")
        if r.status_code != 200:
            self._raise(r, "voice list")
        out = []
        for v in r.json().get("voices", []):
            if v.get("voice_id"):
                out.append(VoiceInfo(v["voice_id"], v.get("name") or v["voice_id"], v.get("category") or ""))
        return out


def default_voice(voices: list[VoiceInfo]) -> Optional[VoiceInfo]:
    """The user's own voices first, then the built-in ('premade') ones."""
    own = [v for v in voices if v.category not in ("premade", "")]
    return (own or voices or [None])[0]
