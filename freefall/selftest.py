"""`freefall --selftest`: checks capture and input locally, without any AI call."""

from __future__ import annotations

import sys
import time

from . import winutil
from .geometry import MAX_LONG_EDGE, resized_size
from .screen import ScreenCapturer
from .speed import SPEEDS
from .winput import default_driver


def run_selftest() -> int:
    winutil.set_dpi_awareness()
    ok = True

    def check(name: str, passed: bool, detail: str = "") -> None:
        nonlocal ok
        ok &= passed
        print(f"[{'PASS' if passed else 'FAIL'}] {name}{': ' + detail if detail else ''}")

    cap = ScreenCapturer(1)
    rect = cap.monitor_rect()
    check("monitor detected", rect.width > 0 and rect.height > 0, f"{rect.width}x{rect.height} at ({rect.left},{rect.top})")
    for name, prof in SPEEDS.items():
        t0 = time.perf_counter()
        frame = cap.frame(prof.max_visual_tokens, prof.jpeg_quality)
        ms = (time.perf_counter() - t0) * 1000
        expect = resized_size(rect.width, rect.height, MAX_LONG_EDGE, prof.max_visual_tokens)
        check(f"capture ({prof.label})", (frame.width, frame.height) == expect,
              f"{frame.width}x{frame.height}, {len(frame.jpeg) // 1024} KB, {ms:.0f} ms")

    drv = default_driver()
    if sys.platform == "win32":
        start = drv.cursor_pos()
        target = (rect.left + rect.width // 2, rect.top + rect.height // 2)
        drv.move(*target)
        got = drv.cursor_pos()
        check("pointer move", abs(got[0] - target[0]) <= 1 and abs(got[1] - target[1]) <= 1, f"{got}")
        drv.move(*start)
        fg = winutil.foreground()
        check("foreground window", True, fg.describe())
    else:
        print("[SKIP] input checks need Windows")
    print("All checks passed." if ok else "Some checks failed.")
    return 0 if ok else 1
