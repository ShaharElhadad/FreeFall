import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # unit tests never download speech models

import pytest
from PIL import Image

from freefall.executor import Executor
from freefall.geometry import Rect
from freefall.screen import ScreenCapturer
from freefall.speed import get_speed
from freefall.winput import RecordingDriver
from freefall.winutil import ForegroundInfo


@pytest.fixture
def fake_screen():
    img = Image.new("RGB", (2560, 1440), (40, 90, 160))
    rect = Rect(0, 0, 2560, 1440)
    return lambda: (img, rect)


@pytest.fixture
def executor(fake_screen):
    ex = Executor(
        RecordingDriver(2560, 1440),
        ScreenCapturer(1, grab_fn=fake_screen),
        blocked_apps=["keepass.exe"],
        foreground=lambda: ForegroundInfo(1, "Notepad", "notepad.exe"),
    )
    ex.speed = get_speed("fastest")
    return ex
