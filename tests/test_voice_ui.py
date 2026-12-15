import numpy as np
import pytest

from freefall.voice import FRAME_SAMPLES, SAMPLE_RATE, Segmenter, is_noise, to_wav


def frames(signal):
    for i in range(0, len(signal) - FRAME_SAMPLES + 1, FRAME_SAMPLES):
        yield signal[i : i + FRAME_SAMPLES]


def test_segmenter_finds_one_utterance():
    rng = np.random.default_rng(0)
    quiet = (rng.normal(0, 60, SAMPLE_RATE)).astype(np.int16)
    t = np.arange(SAMPLE_RATE) / SAMPLE_RATE
    speech = (np.sin(2 * np.pi * 220 * t) * 6000).astype(np.int16)
    audio = np.concatenate([quiet, speech, quiet, quiet])
    seg = Segmenter()
    out = [u for f in frames(audio) if (u := seg.feed(f)) is not None]
    assert len(out) == 1
    assert 0.9 * SAMPLE_RATE < len(out[0]) < 2.2 * SAMPLE_RATE


def test_segmenter_ignores_clicks():
    rng = np.random.default_rng(1)
    audio = rng.normal(0, 60, SAMPLE_RATE * 2).astype(np.int16)
    audio[8000:8200] = 9000  # a short click
    seg = Segmenter()
    assert [u for f in frames(audio) if (u := seg.feed(f)) is not None] == []


def test_wav_and_noise_filter():
    assert to_wav(np.zeros(160, dtype=np.int16))[:4] == b"RIFF"
    assert is_noise("Thank you.") and not is_noise("open notepad")


def test_overlay_renders_offscreen(tmp_path):
    pytest.importorskip("PySide6.QtWidgets")
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as e:  # missing system GL libs
        pytest.skip(str(e))
    from freefall.ui.overlay import Overlay

    app = QApplication.instance() or QApplication([])
    o = Overlay("fast")
    o.set_state("acting")
    o.show_user("Open Notepad and write a shopping list")
    o.show_detail('Type "milk, eggs, bread"')
    o.show_confirm("Send the email to Dana?")
    o.adjustSize()
    img = o.grab()
    assert img.width() == Overlay.WIDTH and img.height() > 60
    assert o.stop.isEnabled()
    o.set_state("done")
    assert not o.stop.isEnabled()
    app.processEvents()
