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

        with winutil.hidden_from_capture(self.exclude()):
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
