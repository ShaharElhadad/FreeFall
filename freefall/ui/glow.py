"""A click-through, capture-excluded layer over the screen.

Draws a soft border in the state's colour while the agent is in control, and
the AI cursor (blue pointer with an attached tag: Figma "Style=Pointer tag")
wherever it acts.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .. import winutil
from ..geometry import Rect
from .strings import direction, tr
from .theme import BLOOMS, STATE_BLOOM, font

GLOW_STATES = {"thinking", "acting", "paused", "confirming"}
CURSOR_HOLD = 1.6  # seconds the AI cursor stays after an action
POINTER = [(6, 4), (21, 11.6), (14.4, 13.6), (11.1, 20.2)]  # design geometry, 26px box


def pointer_path(scale: float = 1.0) -> QPainterPath:
    path = QPainterPath(QPointF(*POINTER[0]) * scale)
    for pt in POINTER[1:]:
        path.lineTo(QPointF(*pt) * scale)
    path.closeSubpath()
    return path


class ScreenGlow(QWidget):
    glow_states = GLOW_STATES  # a copy per instance can add states (the MCP server adds "listening")

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.state = "idle"
        self._cursor: tuple[float, float, float, str] | None = None  # x, y, t0, label
        self._phys: Rect | None = None
        self._dpr = 1.0
        self._t = 0.0
        self._keep_below = None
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
        winutil.set_click_through(hwnd, True)  # (left out of the agent's screenshots per grab, not always)

    def _show(self):
        if not self.isVisible():
            self.show()
            if self._keep_below is not None:
                self._keep_below.raise_()
        self._timer.start(16)

    def set_state(self, state: str) -> None:
        self.state = state
        if state in self.glow_states:
            self._show()
        elif self._cursor is None:
            self._timer.stop()
            self.hide()
        self.update()

    def ripple(self, px: int, py: int, kind: str) -> None:
        """Show the AI cursor at a physical-pixel point for an action of `kind`."""
        if self._phys is None:
            return
        x = (px - self._phys.left) / self._dpr
        y = (py - self._phys.top) / self._dpr
        label = tr("cursor." + kind) if kind else ""
        self._cursor = (x, y, time.monotonic(), label)
        self._show()

    def _tick(self) -> None:
        self._t += 0.016
        if self._cursor and self.state in self.glow_states:
            # While the agent works, its pointer stays where it last acted
            # (the real cursor has gone back to the user).
            x, y, _t0, label = self._cursor
            self._cursor = (x, y, time.monotonic() - CURSOR_HOLD * 0.5, label)
        elif self._cursor and time.monotonic() - self._cursor[2] > CURSOR_HOLD + 0.4:
            self._cursor = None
        if self.state not in self.glow_states and self._cursor is None:
            self._timer.stop()
            self.hide()
        self.update()

    # ---------------------------------------------------------------- paint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.state in self.glow_states:
            self._paint_glow(p, QColor(BLOOMS[STATE_BLOOM[self.state]][1]))
        if self._cursor:
            self._paint_cursor(p)

    def _paint_glow(self, p: QPainter, color: QColor) -> None:
        w, h = self.width(), self.height()
        depth = 40
        for rect, start, end in (
            (QRectF(0, 0, w, depth), QPointF(0, 0), QPointF(0, depth)),
            (QRectF(0, h - depth, w, depth), QPointF(0, h), QPointF(0, h - depth)),
            (QRectF(0, 0, depth, h), QPointF(0, 0), QPointF(depth, 0)),
            (QRectF(w - depth, 0, depth, h), QPointF(w, 0), QPointF(w - depth, 0)),
        ):
            g = QLinearGradient(start, end)
            c0 = QColor(color); c0.setAlphaF(0.5)
            c1 = QColor(color); c1.setAlphaF(0.0)
            g.setColorAt(0, c0)
            g.setColorAt(1, c1)
            p.fillRect(rect, g)

    def _paint_cursor(self, p: QPainter) -> None:
        x, y, t0, label = self._cursor
        age = time.monotonic() - t0
        fade = 1.0 if age < CURSOR_HOLD else max(0.0, 1 - (age - CURSOR_HOLD) / 0.4)
        p.save()
        p.setOpacity(fade)
        # the tip of the pointer (6, 4) sits exactly on the action point
        p.translate(x - 6, y - 4)
        path = pointer_path()
        p.setPen(QPen(QColor(0, 0, 0, 50), 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path.translated(0, 1.5))
        p.setPen(QPen(QColor("#FFFFFF"), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(path)
        brand = QColor("#2F6FEB")
        p.setPen(QPen(brand, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(brand)
        p.drawPath(path)
        if label:
            f = font(12, QFont.DemiBold)
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(label) + 20
            rtl = direction() == Qt.RightToLeft
            # RTL: the tag hangs below-left of the pointer tail; LTR: below-right
            tag = QRectF(10 - tw if rtl else 16, 20, tw, 24)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 45))
            p.drawRoundedRect(tag.translated(0, 2), 10, 10)
            p.setBrush(brand)
            p.drawRoundedRect(tag, 10, 10)
            p.setFont(f)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(tag, Qt.AlignCenter, label)
        p.restore()
