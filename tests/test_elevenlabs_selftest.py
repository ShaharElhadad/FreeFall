"""ElevenLabs client (mocked HTTP), voice selection, speaker fallback, UIA self-test check, painted shadows."""

import json
import threading

import httpx
import numpy as np
import pytest

from freefall import selftest
from freefall.elevenlabs import ElevenLabs, ElevenLabsError, VoiceInfo, default_voice
from freefall.uia import Inspector, UIElement


def client(handler):
    return ElevenLabs("test-key", transport=httpx.MockTransport(handler))


def test_transcribe_sends_key_model_and_language():
    seen = {}

    def handler(req: httpx.Request):
        seen["key"] = req.headers["xi-api-key"]
        seen["path"] = req.url.path
        seen["body"] = req.content
        return httpx.Response(200, json={"text": " שלום עולם "})

    text = client(handler).transcribe(b"RIFFfake", language="he", model="scribe_v2")
    assert text == "שלום עולם"
    assert seen["key"] == "test-key" and seen["path"] == "/v1/speech-to-text"
    assert b'name="model_id"' in seen["body"] and b"scribe_v2" in seen["body"]
    assert b'name="language_code"' in seen["body"] and b"he" in seen["body"]
    assert b'filename="speech.wav"' in seen["body"]


def test_transcribe_falls_back_when_model_unavailable():
    models = []

    def handler(req):
        body = req.content
        if b"scribe_v3" in body:
            models.append("scribe_v3")
            return httpx.Response(422, json={"detail": "model_id scribe_v3 not found"})
        models.append("scribe_v2")
        return httpx.Response(200, json={"text": "ok"})

    assert client(handler).transcribe(b"x") == "ok"
    assert models == ["scribe_v3", "scribe_v2"]


def test_bad_key_is_a_clear_error():
    with pytest.raises(ElevenLabsError, match="API key"):
        client(lambda req: httpx.Response(401, json={"detail": "invalid"})).transcribe(b"x")
    with pytest.raises(ElevenLabsError):
        ElevenLabs("")


def test_synthesize_returns_pcm_and_asks_for_raw_audio():
    pcm = np.array([0, 1000, -1000, 32767], dtype="<i2")
    seen = {}

    def handler(req):
        seen["url"] = str(req.url)
        seen["json"] = json.loads(req.content)
        return httpx.Response(200, content=pcm.tobytes())

    out = client(handler).synthesize("שלום", "voice123", "eleven_v3", "he")
    assert out.dtype == np.int16 and list(out) == list(pcm)
    assert "/v1/text-to-speech/voice123" in seen["url"] and "output_format=pcm_22050" in seen["url"]
    assert seen["json"] == {"text": "שלום", "model_id": "eleven_v3", "language_code": "he"}


def test_voices_and_default_voice():
    def handler(req):
        return httpx.Response(200, json={"voices": [
            {"voice_id": "a", "name": "Rachel", "category": "premade"},
            {"voice_id": "b", "name": "My clone", "category": "cloned"},
        ]})

    voices = client(handler).voices()
    assert [v.name for v in voices] == ["Rachel", "My clone"]
    assert default_voice(voices).voice_id == "b"
    assert default_voice([VoiceInfo("a", "Rachel", "premade")]).voice_id == "a"
    assert default_voice([]) is None


def test_make_transcriber_is_local_first_and_cloud_only_when_chosen():
    from freefall.voice import ElevenLabsTranscriber, LocalWhisperTranscriber, make_transcriber

    t = make_transcriber("auto", openai_key="o", openai_model="m", local_model="tiny",
                         elevenlabs_key="k", elevenlabs_model="scribe_v2")
    assert isinstance(t, LocalWhisperTranscriber) and t.model == "tiny"  # no keys needed, no cloud
    t = make_transcriber("elevenlabs", openai_key=None, openai_model="m", local_model="tiny",
                         elevenlabs_key="k", elevenlabs_model="scribe_v2")
    assert isinstance(t, ElevenLabsTranscriber) and t.model == "scribe_v2"
    assert make_transcriber("elevenlabs", openai_key="o", openai_model="m", local_model="small",
                            elevenlabs_key=None) is None


def test_speaker_uses_windows_voice_without_a_key():
    from freefall.tts import Speaker

    sp = Speaker(engine="elevenlabs", elevenlabs_key=None)
    assert sp.engine == "windows"
    sp.configure(engine="elevenlabs", elevenlabs_key="k", voice_id="v")
    assert sp.engine == "elevenlabs"


def test_speaker_falls_back_when_elevenlabs_fails(monkeypatch):
    from freefall import tts

    errors, spoken = [], []
    done = threading.Event()
    sp = tts.Speaker(engine="elevenlabs", elevenlabs_key="k", voice_id="v", on_error=errors.append,
                     on_busy=lambda b: None if b else done.set())
    monkeypatch.setattr(sp, "_elevenlabs", lambda text: (errors.append("x"), False)[1])
    monkeypatch.setattr(sp, "_windows", lambda text: spoken.append(text))
    sp.say("hello")
    assert done.wait(5)
    assert spoken == ["hello"] and errors


# ------------------------------------------------------------------ self-test


class FakeInspector(Inspector):
    available = True

    def __init__(self, elements, error=None):
        super().__init__()
        self._elements, self._error = elements, error

    def snapshot(self, hwnd, query="", include_text=False, bounds=None):
        self.last_path = "cached" if self._elements else None
        self.last_error = self._error
        return self._elements


def el(i, name):
    return UIElement(i, "Button", name, (0, 0, 10, 10))


def test_selftest_uia_pass():
    checks = selftest.check_ui_automation(targets=lambda: [("taskbar", 1)],
                                          make=lambda: FakeInspector([el(1, "Start"), el(2, "")]))
    assert [c.status for c in checks] == ["PASS"]
    assert "2 elements (1 named)" in checks[0].detail and "via cached" in checks[0].detail


def test_selftest_uia_problem_is_a_warning_with_the_reason():
    checks = selftest.check_ui_automation(targets=lambda: [("taskbar", 1), ("foreground window", 2)],
                                          make=lambda: FakeInspector([], "ElementFromHandle: COMError"))
    assert [c.status for c in checks] == ["WARN", "WARN"]
    assert "COMError" in checks[0].detail
    text = selftest.report(checks)
    assert "with warnings" in text


def test_selftest_uia_unavailable_and_timeout():
    checks = selftest.check_ui_automation(targets=lambda: [("taskbar", 1)], make=Inspector)
    assert checks[0].status == "WARN"
    slow = threading.Event()
    checks = selftest.check_ui_automation(timeout=0.2, targets=lambda: (slow.wait(2), [])[1], make=lambda: FakeInspector([]))
    assert checks[0].status == "WARN" and "no answer" in checks[0].detail


def test_report_fails_only_on_fail():
    assert "Some checks failed" in selftest.report([selftest.Check("FAIL", "x")])
    assert selftest.report([selftest.Check("PASS", "x")]).endswith("All checks passed.")
