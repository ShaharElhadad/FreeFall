"""Screen capture. Images live in memory only and are never written to disk."""

from __future__ import annotations

import base64
import io
import threading
from dataclasses import dataclass

from PIL import Image

from .geometry import MAX_LONG_EDGE, FrameGeometry, Rect, resized_size


@dataclass
class Frame:
    """A screenshot as the model sees it, plus how to map it back."""

    geometry: FrameGeometry
    jpeg: bytes
    width: int
    height: int

    media_type: str = "image/jpeg"

    @property
    def b64(self) -> str:
        return base64.b64encode(self.jpeg).decode("ascii")

    @property
    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{self.b64}"


def encode(img: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue()


_GRAB_LOCK = threading.Lock()  # grabs from several threads never overlap (capture exclusion is shared)


class ScreenCapturer:
    """Grabs one monitor with mss. `grab_fn` can be injected for tests."""

    def __init__(self, monitor_index: int = 1, grab_fn=None, exclude=None):
        self.monitor_index = monitor_index
        self._grab_fn = grab_fn
        # Our own windows (bar, glow): kept out of every grab, see winutil.hidden_from_capture.
        self.exclude = exclude or (lambda: [])
        self._local = threading.local()  # mss handles are per-thread

    # -- raw capture ---------------------------------------------------------

    def _mss(self):
        sct = getattr(self._local, "sct", None)
        if sct is None:
            import mss

            sct = getattr(mss, "MSS", mss.mss)()
            self._local.sct = sct
        return sct

    def monitor_rect(self) -> Rect:
        if self._grab_fn is not None:
            img, rect = self._grab_fn()
            return rect
        mons = self._mss().monitors
        idx = self.monitor_index if 0 < self.monitor_index < len(mons) else 1
        m = mons[idx]
        return Rect(m["left"], m["top"], m["width"], m["height"])

    def grab(self, rect: Rect | None = None) -> tuple[Image.Image, Rect]:
        if self._grab_fn is not None:
            img, mon = self._grab_fn()
            if rect is None:
                return img, mon
            box = (rect.left - mon.left, rect.top - mon.top, rect.right - mon.left, rect.bottom - mon.top)
            return img.crop(box), rect
        rect = rect or self.monitor_rect()
        from . import winutil

        with _GRAB_LOCK, winutil.hidden_from_capture(self.exclude()):
            shot = self._mss().grab(
                {"left": rect.left, "top": rect.top, "width": rect.width, "height": rect.height}
            )
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return img, rect

    # -- model-ready frames --------------------------------------------------

    def frame(self, max_visual_tokens: int, quality: int = 85) -> Frame:
        img, rect = self.grab()
        w, h = resized_size(img.width, img.height, MAX_LONG_EDGE, max_visual_tokens)
        if (w, h) != img.size:
            img = img.resize((w, h), Image.LANCZOS)
        geo = FrameGeometry(rect, w, h)
        return Frame(geo, encode(img, quality), w, h)

    def zoom(self, geo: FrameGeometry, region: tuple[float, float, float, float],
             max_visual_tokens: int, quality: int = 90) -> Frame:
        """Crop a region (model coordinates) at full resolution and scale it up
        to fill the image budget, so small text becomes legible."""
        target = geo.region_to_screen(*region)
        img, _ = self.grab(target)
        w, h = resized_size(img.width * 8, img.height * 8, MAX_LONG_EDGE, max_visual_tokens)
        img = img.resize((w, h), Image.LANCZOS)
        return Frame(FrameGeometry(target, w, h), encode(img, quality), w, h)


# ------------------------------------------------------------- the live view


def signature(img: Image.Image) -> "list[int]":
    """A tiny grey thumbnail: enough to tell whether the screen changed."""
    return list(img.convert("L").resize((48, 27), Image.BILINEAR).tobytes())


def difference(a: "list[int]", b: "list[int]") -> float:
    if not a or not b:
        return 1.0
    return sum(abs(x - y) for x, y in zip(a, b)) / (255.0 * len(a))


class LiveView:
    """Watches the screen continuously while the agent acts (a few small frames a
    second), so the model can be told what happened *during* its actions, not
    only what the screen looks like at the end."""

    def __init__(self, capturer: ScreenCapturer, fps: float = 8.0, keep: int = 80):
        self.capturer = capturer
        self.interval = 1.0 / fps
        self.keep = keep
        self.frames: list[tuple[float, Image.Image, list[int]]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.t0 = 0.0

    def start(self) -> None:
        import time

        self.t0 = time.monotonic()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="freefall-liveview", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        import time

        while not self._stop.is_set():
            t = time.monotonic()
            try:
                img, _ = self.capturer.grab()
                small = img.copy()
                small.thumbnail((640, 640))
                self.frames.append((t - self.t0, small, signature(small)))
                if len(self.frames) > self.keep:
                    self.frames.pop(0)
            except Exception:
                pass
            self._stop.wait(max(0.0, self.interval - (time.monotonic() - t)))

    def stop(self) -> list[tuple[float, Image.Image, list[int]]]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        return list(self.frames)


def moments(frames, final_sig: "list[int]", limit: int = 2, threshold: float = 0.04):
    """Frames that show something different from both the start and the end (a dialog
    that came and went, a loading screen): the most distinct ones, in time order."""
    if len(frames) < 3:
        return []
    first = frames[0][2]
    picked = []
    last_sig = None
    for t, img, sig in frames[1:]:
        away = min(difference(sig, first), difference(sig, final_sig))
        if away < threshold:
            continue
        if last_sig is not None and difference(sig, last_sig) < threshold:
            continue  # same moment as the one just picked
        picked.append((away, t, img))
        last_sig = sig
    picked.sort(key=lambda x: -x[0])
    return sorted([(t, img) for _a, t, img in picked[:limit]], key=lambda x: x[0])


def wait_settled(capturer: ScreenCapturer, max_s: float, min_s: float = 0.05, interval: float = 0.06,
                 still: float = 0.004) -> float:
    """Wait until the screen stops changing (two equal looks in a row), at most max_s.
    Returns how long it took. Faster than a fixed pause, and waits longer for slow pages."""
    import time

    t0 = time.monotonic()
    time.sleep(min_s)
    prev = None
    while True:
        try:
            img, _ = capturer.grab()
            sig = signature(img)
        except Exception:
            break
        if prev is not None and difference(sig, prev) <= still:
            break
        prev = sig
        if time.monotonic() - t0 >= max_s:
            break
        time.sleep(interval)
    return time.monotonic() - t0
