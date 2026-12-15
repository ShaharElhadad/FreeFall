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


# --------------------------------------------------------------- path helpers

Point = tuple[float, float]


def catmull_rom(points: list[Point], closed: bool = False, spacing: float = 4.0) -> list[Point]:
    """A smooth curve through every point (centripetal-ish uniform Catmull-Rom),
    sampled roughly every `spacing` units."""
    if len(points) < 3:
        return list(points)
    pts = list(points)
    if closed:
        ext = [pts[-1]] + pts + [pts[0], pts[1]]
        segments = len(pts)
    else:
        ext = [pts[0]] + pts + [pts[-1]]
        segments = len(pts) - 1
    out: list[Point] = []
    for i in range(segments):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        seg_len = math.dist(p1, p2)
        n = max(1, int(seg_len / spacing))
        for s in range(n):
            t = s / n
            t2, t3 = t * t, t * t * t
            out.append(tuple(
                0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                       + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3)
                for k in (0, 1)
            ))
    out.append(pts[0] if closed else pts[-1])
    return out


def densify(points: list[tuple[int, int]], max_step: float = 5.0) -> list[tuple[int, int]]:
    """Insert points so consecutive points are at most `max_step` apart."""
    if not points:
        return []
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        d = math.dist(a, b)
        n = max(1, math.ceil(d / max_step))
        for i in range(1, n + 1):
            out.append((round(a[0] + (b[0] - a[0]) * i / n), round(a[1] + (b[1] - a[1]) * i / n)))
    # drop exact repeats
    dedup = [out[0]]
    for p in out[1:]:
        if p != dedup[-1]:
            dedup.append(p)
    return dedup
