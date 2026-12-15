"""Screenshot sizing and coordinate mapping.

The model sees a *scaled* screenshot. Every coordinate it sends back lives in
that scaled space, and we map it back to physical desktop pixels before acting.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Image limits for high-resolution vision models (Claude 4.7 and later).
MAX_LONG_EDGE = 2576
MAX_VISUAL_TOKENS = 4784


def visual_tokens(width: int, height: int) -> int:
    return math.ceil(width / 28) * math.ceil(height / 28)


def resized_size(width: int, height: int, max_edge: int, max_tokens: int) -> tuple[int, int]:
    """Largest aspect-preserving size that fits both the edge and token limits.

    Mirrors the server-side resize rule, so an image sent at this size is used
    as-is and coordinates need no further correction.
    """

    def fits(w: int, h: int) -> bool:
        return (
            math.ceil(w / 28) * 28 <= max_edge
            and math.ceil(h / 28) * 28 <= max_edge
            and visual_tokens(w, h) <= max_tokens
        )

    if fits(width, height):
        return width, height
    if height > width:
        h, w = resized_size(height, width, max_edge, max_tokens)
        return w, h
    aspect = width / height
    lo, hi = 1, width  # lo always fits; hi never fits
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if fits(mid, max(round(mid / aspect), 1)):
            lo = mid
        else:
            hi = mid
    return lo, max(round(lo / aspect), 1)


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


@dataclass(frozen=True)
class FrameGeometry:
    """Maps between model (screenshot) space and physical desktop space."""

    monitor: Rect  # physical pixels, virtual-desktop coordinates
    model_width: int
    model_height: int

    @property
    def sx(self) -> float:
        return self.monitor.width / self.model_width

    @property
    def sy(self) -> float:
        return self.monitor.height / self.model_height

    def clamp_model(self, x: float, y: float) -> tuple[int, int]:
        cx = min(max(int(round(x)), 0), self.model_width - 1)
        cy = min(max(int(round(y)), 0), self.model_height - 1)
        return cx, cy

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        cx, cy = self.clamp_model(x, y)
        px = self.monitor.left + int((cx + 0.5) * self.sx)
        py = self.monitor.top + int((cy + 0.5) * self.sy)
        px = min(px, self.monitor.right - 1)
        py = min(py, self.monitor.bottom - 1)
        return px, py

    def to_model(self, px: int, py: int) -> tuple[int, int]:
        x = (px - self.monitor.left) / self.sx
        y = (py - self.monitor.top) / self.sy
        return self.clamp_model(x, y)

    def region_to_screen(self, x0: float, y0: float, x1: float, y1: float) -> Rect:
        ax, ay = self.to_screen(min(x0, x1), min(y0, y1))
        bx, by = self.to_screen(max(x0, x1), max(y0, y1))
        return Rect(ax, ay, max(bx - ax, 1), max(by - ay, 1))
