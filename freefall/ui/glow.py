"""A click-through, capture-excluded layer over the screen.

Draws a soft glowing border while the agent is in control, and a ripple wherever
it clicks, so the user can always see what is happening.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import winutil
from ..geometry import Rect

COLORS = {
    "thinking": QColor("#bf5af2"),
    "acting": QColor("#30d158"),
    "paused": QColor("#ffd60a"),
    "confirming": QColor("#ff9f0a"),
}


class ScreenGlow(QWidget):
    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.state = "idle"
        self._ripples: list[tuple[float, float, float, str]] = []  # x, y, t0, kind
        self._phys: Rect | None = None
        self._dpr = 1.0
        self._t = 0.0
        self._keep_below = None  # a window that must stay above this layer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def stay_below(self, window) -> None:
        self._keep_below = window

    def cover(self, screen, physical: Rect) -> None:
        self.setGeometry(screen.geometry())
        self._phys = physical
        self._dpr = screen.devicePixelRatio() or 1.0

    def showEvent(self, e):
        super().showEvent(e)
        hwnd = int(self.winId())
        winutil.exclude_from_capture(hwnd)
        winutil.set_click_through(hwnd, True)

    def set_state(self, state: str) -> None:
        self.state = state
        active = state in COLORS
        if active and not self.isVisible():
            self.show()
            self._timer.start(16)
            if self._keep_below is not None:
                self._keep_below.raise_()
        elif not active and self.isVisible() and not self._ripples:
            self.hide()
            self._timer.stop()
        self.update()

    def ripple(self, px: int, py: int, kind: str) -> None:
        if self._phys is None:
            return
        x = (px - self._phys.left) / self._dpr
        y = (py - self._phys.top) / self._dpr
        self._ripples.append((x, y, time.monotonic(), kind))
        if not self.isVisible():
            self.show()
            if self.parent() is None and self._keep_below is not None:
                self._keep_below.raise_()
        self._timer.start(16)

    def _tick(self) -> None:
        self._t += 0.016
        now = time.monotonic()
        self._ripples = [r for r in self._ripples if now - r[2] < 0.7]
        if self.state not in COLORS and not self._ripples:
            self._timer.stop()
            self.hide()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = COLORS.get(self.state)
        if color is not None:
            w, h = self.width(), self.height()
            for i in range(10):
                c = QColor(color)
                c.setAlpha(max(0, 120 - i * 12))
                p.setPen(QPen(c, 2))
                p.drawRoundedRect(QRectF(i, i, w - 2 * i - 1, h - 2 * i - 1), 10, 10)
            # a soft sweep along the top edge while working
            pos = (self._t * 0.35) % 1.0
            grad = QLinearGradient(0, 0, w, 0)
            clear = QColor(color)
            clear.setAlpha(0)
            bright = QColor(color)
            bright.setAlpha(220)
            grad.setColorAt(max(pos - 0.15, 0.0), clear)
            grad.setColorAt(pos, bright)
            grad.setColorAt(min(pos + 0.15, 1.0), clear)
            p.fillRect(QRectF(0, 0, w, 4), grad)
        now = time.monotonic()
        for x, y, t0, kind in self._ripples:
            age = (now - t0) / 0.7
            r = 8 + 28 * age
            c = QColor("#ffffff" if kind != "drop" else "#64d2ff")
            c.setAlpha(int(230 * (1 - age)))
            p.setPen(QPen(c, 3))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x, y), r, r)
            inner = QColor(COLORS["acting"])
            inner.setAlpha(int(200 * (1 - age)))
            p.setBrush(inner)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(x, y), 5, 5)
