"""`freefall --selftest`: checks capture, input and UI Automation locally, without any AI call.

Results go to stdout and to `%APPDATA%\\Freefall\\selftest.txt`, so they can be
read from the windowed exe (which has no console) and from the tray menu.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

PASS, WARN, FAIL, SKIP = "PASS", "WARN", "FAIL", "SKIP"


@dataclass
class Check:
    status: str
    name: str
    detail: str = ""

    def line(self) -> str:
        return f"[{self.status}] {self.name}{': ' + self.detail if self.detail else ''}"


def _uia_targets() -> list[tuple[str, int]]:
    """Windows that always exist on a desktop: the taskbar, then the focused window."""
    out: list[tuple[str, int]] = []
    if sys.platform != "win32":
        return out
    user32 = ctypes.windll.user32
    tray = user32.FindWindowW("Shell_TrayWnd", None)
    if tray:
        out.append(("taskbar", tray))
    fg = user32.GetForegroundWindow()
    if fg and fg != tray:
        out.append(("foreground window", fg))
    return out


def check_ui_automation(timeout: float = 20.0,
                        targets: Optional[Callable[[], list[tuple[str, int]]]] = None,
                        make: Optional[Callable] = None) -> list[Check]:
    """Read the accessibility tree of a real window on a worker thread (as the
    app does). A failure is a warning, not an error: Freefall then works from
    screenshots alone, just with less precise clicks on small controls."""
    from . import uia

    make = make or uia.make_inspector
    targets = targets or _uia_targets
    result: list[Check] = []

    def work() -> None:
        try:
            insp = make()
        except Exception as e:
            result.append(Check(WARN, "UI Automation", f"{type(e).__name__}: {e}"))
            return
        if not getattr(insp, "available", False):
            result.append(Check(WARN, "UI Automation", uia.last_error or "not available"))
            return
        found = targets()
        if not found:
            result.append(Check(SKIP, "UI Automation", "no window to read"))
            return
        for label, hwnd in found:
            t0 = time.perf_counter()
            try:
                elements = insp.snapshot(hwnd)
            except Exception as e:
                result.append(Check(WARN, f"UI Automation ({label})", f"{type(e).__name__}: {e}"))
                continue
            ms = (time.perf_counter() - t0) * 1000
            if elements:
                named = sum(1 for e in elements if e.name)
                result.append(Check(PASS, f"UI Automation ({label})",
                                    f"{len(elements)} elements ({named} named), {ms:.0f} ms, via {insp.last_path}"))
                return  # one readable window is enough
            result.append(Check(WARN, f"UI Automation ({label})", insp.last_error or "no elements"))

    t = threading.Thread(target=work, name="freefall-selftest-uia", daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        return [Check(WARN, "UI Automation", f"no answer within {timeout:.0f} s")]
    return result


def collect() -> list[Check]:
    from . import winutil
    from .geometry import MAX_LONG_EDGE, resized_size
    from .screen import ScreenCapturer
    from .speed import SPEEDS
    from .winput import default_driver

    winutil.set_dpi_awareness()
    checks: list[Check] = []
    cap = ScreenCapturer(1)
    rect = cap.monitor_rect()
    checks.append(Check(PASS if rect.width > 0 and rect.height > 0 else FAIL, "monitor detected",
                        f"{rect.width}x{rect.height} at ({rect.left},{rect.top})"))
    for prof in SPEEDS.values():
        t0 = time.perf_counter()
        frame = cap.frame(prof.max_visual_tokens, prof.jpeg_quality)
        ms = (time.perf_counter() - t0) * 1000
        expect = resized_size(rect.width, rect.height, MAX_LONG_EDGE, prof.max_visual_tokens)
        checks.append(Check(PASS if (frame.width, frame.height) == expect else FAIL, f"capture ({prof.label})",
                            f"{frame.width}x{frame.height}, {len(frame.jpeg) // 1024} KB, {ms:.0f} ms"))

    if sys.platform == "win32":
        drv = default_driver()
        start = drv.cursor_pos()
        target = (rect.left + rect.width // 2, rect.top + rect.height // 2)
        drv.move(*target)
        got = drv.cursor_pos()
        ok = abs(got[0] - target[0]) <= 1 and abs(got[1] - target[1]) <= 1
        checks.append(Check(PASS if ok else FAIL, "pointer move", f"{got}"))
        drv.move(*start)
        checks.append(Check(PASS, "foreground window", winutil.foreground().describe()))
    else:
        checks.append(Check(SKIP, "input", "needs Windows"))
    checks.extend(check_ui_automation())
    return checks


def report(checks: list[Check]) -> str:
    failed = any(c.status == FAIL for c in checks)
    warned = any(c.status == WARN for c in checks)
    lines = [c.line() for c in checks]
    if failed:
        lines.append("Some checks failed.")
    elif warned:
        lines.append("All required checks passed (with warnings).")
    else:
        lines.append("All checks passed.")
    return "\n".join(lines)


def report_path() -> Path:
    from .config import app_dir

    return app_dir() / "selftest.txt"


def run_selftest() -> int:
    checks = collect()
    text = report(checks)
    print(text)
    try:
        path = report_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + text + "\n", encoding="utf-8")
    except OSError:
        pass
    return 1 if any(c.status == FAIL for c in checks) else 0
