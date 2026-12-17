"""Transcription for agents: recordings and the microphone."""

import asyncio
import json

import httpx
import numpy as np
import pytest

from freefall import transcribe as tr
from freefall.config import Settings
from freefall.elevenlabs import ElevenLabs

WORDS = [
    {"text": "שלום", "start": 0.0, "end": 0.4, "type": "word", "speaker_id": "speaker_0"},
    {"text": " ", "start": 0.4, "end": 0.5, "type": "spacing", "speaker_id": "speaker_0"},
    {"text": "לכולם", "start": 0.5, "end": 1.0, "type": "word", "speaker_id": "speaker_0"},
    {"text": "היי", "start": 1.3, "end": 1.6, "type": "word", "speaker_id": "speaker_1"},
    {"text": "(laughs)", "start": 1.6, "end": 1.9, "type": "audio_event", "speaker_id": "speaker_1"},
    {"text": "נתחיל", "start": 65.0, "end": 65.5, "type": "word", "speaker_id": "speaker_1"},
]


def test_words_become_lines_by_speaker_and_pause():
    segs = tr.segments_from_words(WORDS)
    assert [(s.text, s.speaker) for s in segs] == [("שלום לכולם", "speaker_0"), ("היי", "speaker_1"),
                                                  ("נתחיל", "speaker_1")]
    t = tr.Transcript("שלום לכולם היי נתחיל", "ElevenLabs", segs)
    assert t.render(timestamps=True, speakers=True).splitlines() == [
        "[00:00] Speaker 1: שלום לכולם", "[00:01] Speaker 2: היי", "[01:05] Speaker 2: נתחיל"]
    assert t.render(False, False) == "שלום לכולם היי נתחיל"


def keys(available):
    return lambda name: "key" if name in available else None


def test_transcribe_file_with_elevenlabs_speakers(tmp_path):
    rec = tmp_path / "meeting.m4a"
    rec.write_bytes(b"fake audio")
    seen = {}

    def handler(req):
        seen["body"] = req.content
        return httpx.Response(200, json={"text": "שלום לכולם היי נתחיל", "language_code": "heb", "words": WORDS})

    factory = lambda key: ElevenLabs(key, transport=httpx.MockTransport(handler))  # noqa: E731
    t = tr.transcribe_file(str(rec), "he", speakers=True, timestamps=True, settings=Settings(transcriber="elevenlabs"),
                           keys=keys({"elevenlabs"}), elevenlabs_factory=factory)
    assert t.engine == "ElevenLabs" and t.language == "heb" and len(t.segments) == 3
    assert b'name="diarize"' in seen["body"] and b"true" in seen["body"]
    assert b'filename="meeting.m4a"' in seen["body"] and b"fake audio" in seen["body"]


def test_falls_back_to_openai_and_explains_problems(tmp_path):
    rec = tmp_path / "note.ogg"
    rec.write_bytes(b"x")

    class FakeOpenAI:
        def __init__(self, key):
            self.audio = type("A", (), {"transcriptions": type("T", (), {
                "create": staticmethod(lambda file, **kw: type("R", (), {"text": " hello "})())})()})()

    t = tr.transcribe_file(str(rec), settings=Settings(transcriber="openai"), keys=keys({"openai"}),
                           openai_factory=FakeOpenAI)
    assert (t.text, t.engine) == ("hello", "OpenAI")
    with pytest.raises(tr.TranscribeError, match="not an audio or video"):
        tr.transcribe_file(str(tmp_path / "x.pdf"), settings=Settings(), keys=keys({"openai"})) \
            if (tmp_path / "x.pdf").write_bytes(b"x") else None
    with pytest.raises(tr.TranscribeError, match="not found"):
        tr.transcribe_file(str(tmp_path / "missing.mp3"), settings=Settings(), keys=keys({"openai"}))


def test_no_engine_says_how_to_set_one_up(tmp_path, monkeypatch):
    rec = tmp_path / "a.wav"
    rec.write_bytes(b"x")
    monkeypatch.setattr(tr, "available_engines", lambda s, k: [])
    with pytest.raises(tr.TranscribeError, match="faster-whisper"):
        tr.transcribe_file(str(rec), settings=Settings(), keys=keys(set()))


def speech(frames_silence_before=5, frames_speech=30, frames_silence_after=40):
    quiet = [np.zeros(480, dtype=np.int16)] * frames_silence_before
    loud = [(np.sin(np.arange(480) / 3) * 8000).astype(np.int16)] * frames_speech
    tail = [np.zeros(480, dtype=np.int16)] * frames_silence_after
    it = iter(quiet + loud + tail)
    return lambda: next(it, None)


def test_record_until_the_user_pauses():
    pcm = tr.record_utterance(frames=speech())
    assert pcm is not None and pcm.size >= 30 * 480
    assert tr.record_utterance(wait_seconds=0, frames=lambda: np.zeros(480, dtype=np.int16)) is None


def test_listen_returns_what_was_said():
    class Fake:
        def transcribe(self, pcm, language=""):
            return "תפתח את הדואר"

    assert tr.listen(frames=speech(), transcriber=Fake(), settings=Settings()) == "תפתח את הדואר"


def test_mcp_tools(executor, tmp_path, monkeypatch):
    from mcp.client import Client

    from freefall.mcp_server import Desktop, build_server
    from freefall.winutil import ForegroundInfo

    rec = tmp_path / "voice.ogg"
    rec.write_bytes(b"x")
    monkeypatch.setattr(tr, "transcribe_file", lambda *a, **k: tr.Transcript("hello there", "OpenAI"))
    monkeypatch.setattr(tr, "listen", lambda *a, **k: "open my email")
    executor.foreground = lambda: ForegroundInfo(1, "N", "n.exe")
    s = Settings()
    s.keep_action_log = False
    d = Desktop(s, executor=executor)

    async def go():
        async with Client(build_server(d)) as c:
            return (await c.call_tool("transcribe", {"file": str(rec), "speakers": True}),
                    await c.call_tool("listen", {}))

    t, heard = asyncio.run(go())
    assert "hello there" in t.content[0].text and "needs ElevenLabs" in t.content[0].text
    assert heard.content[0].text == "The user said: open my email"


def test_local_is_the_default_engine(tmp_path, monkeypatch):
    from freefall import localstt

    rec = tmp_path / "talk.mp3"
    rec.write_bytes(b"x")
    Seg = type("S", (), {})
    s1 = Seg(); s1.start, s1.end, s1.text = 0.0, 2.0, " שלום "
    monkeypatch.setattr(localstt, "transcribe_path", lambda path, language="", name="": ([s1], "he"))
    t = tr.transcribe_file(str(rec), timestamps=True, settings=Settings(), keys=keys({"elevenlabs", "openai"}))
    assert t.engine == "local Whisper" and t.language == "he"
    assert t.render(timestamps=True, speakers=False) == "[00:00] שלום"


def test_live_preview_while_speaking():
    """The listener shows words while the user is still talking (local engine)."""
    import threading
    import time

    from freefall.voice import VoiceListener

    class Live:
        live = True

        def transcribe(self, pcm, language=""):
            return "final"

        def preview(self, pcm, language=""):
            return f"so far {pcm.size // 480} frames"

    partials, finals = [], []
    vl = VoiceListener(Live(), on_text=finals.append, on_partial=partials.append, preview_every=0.05)
    loud = (np.sin(np.arange(480) / 3) * 8000).astype(np.int16).reshape(-1, 1)
    for _ in range(5):
        vl._callback(np.zeros((480, 1), dtype=np.int16), 480, None, None)
    for _ in range(60):
        vl._callback(loud, 480, None, None)
        time.sleep(0.003)
    time.sleep(0.2)
    assert partials and partials[0].startswith("so far")
