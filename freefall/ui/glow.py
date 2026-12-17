"""A click-through, capture-excluded layer over the screen.

Draws a soft border in the state's colour while the agent is in control, the
AI cursor (blue pointer with an attached tag: Figma "Style=Pointer tag")
wherever it acts, gliding there at the chosen mouse speed, and the agent's
on-screen marks: text bubbles, arrows and circles that show or teach without
clicking anything.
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
LIME = "#C6F432"  # the accent of the "ff" logo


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
        self.travel_s = 0.0  # mouse speed: how long the pointer glides to its next point
        self._from: tuple[float, float] | None = None
        self._moved_at = 0.0
        self.marks: list[dict] = []  # on-screen text, arrows, circles (logical pixels)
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
        if self._cursor is not None and self.travel_s > 0:
            self._from = self._pointer_now()
            self._moved_at = time.monotonic()
        else:
            self._from = None
        self._cursor = (x, y, time.monotonic(), label)
        self._show()

    def _pointer_now(self) -> tuple[float, float]:
        """Where the drawn pointer is this instant (it glides between points)."""
        x, y, _t0, _label = self._cursor
        if self._from is None or self.travel_s <= 0:
            return x, y
        k = min((time.monotonic() - self._moved_at) / self.travel_s, 1.0)
        k = 1 - (1 - k) ** 3  # ease out
        return self._from[0] + (x - self._from[0]) * k, self._from[1] + (y - self._from[1]) * k

    # ------------------------------------------------------------ on-screen marks

    def annotate(self, marks: list, clear: bool = False, seconds: float = 14.0) -> None:
        """Show the agent's marks. Each: {"kind": "text"|"arrow"|"circle", physical "at"/"points"/
        "box", "text", "color", "text_color"}. They fade after `seconds`."""
        if clear:
            self.marks = []
        if self._phys is None:
            return
        now = time.monotonic()
        L = lambda px, py: ((px - self._phys.left) / self._dpr, (py - self._phys.top) / self._dpr)  # noqa: E731
        for m in marks:
            m = dict(m)
            if "at" in m:
                m["at"] = L(*m["at"])
            if "points" in m:
                m["points"] = [L(*pt) for pt in m["points"]]
            if "box" in m:
                x0, y0 = L(m["box"][0], m["box"][1])
                x1, y1 = L(m["box"][2], m["box"][3])
                m["box"] = (x0, y0, x1, y1)
            m["until"] = now + seconds
            self.marks.append(m)
        self._show()

    def clear_marks(self) -> None:
        self.marks = []
        self.update()

    def _tick(self) -> None:
        self._t += 0.016
        if self._cursor and self.state in self.glow_states:
            # While the agent works, its pointer stays where it last acted
            # (the real cursor has gone back to the user).
            x, y, _t0, label = self._cursor
            self._cursor = (x, y, time.monotonic() - CURSOR_HOLD * 0.5, label)
        elif self._cursor and time.monotonic() - self._cursor[2] > CURSOR_HOLD + 0.4:
            self._cursor = None
        now = time.monotonic()
        self.marks = [m for m in self.marks if m["until"] > now]
        if self.state not in self.glow_states and self._cursor is None and not self.marks:
            self._timer.stop()
            self.hide()
        self.update()

    # ---------------------------------------------------------------- paint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.state in self.glow_states:
            self._paint_glow(p, QColor(BLOOMS[STATE_BLOOM[self.state]][1]))
        for m in self.marks:
            self._paint_mark(p, m)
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
        _x, _y, t0, label = self._cursor
        x, y = self._pointer_now()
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
        # FreeFall's pointer, in the colours of its "ff" mark: ink body, lime tag
        ink = QColor("#121214")
        brand = QColor(LIME)
        p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(ink)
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
            p.setPen(QColor("#121214"))
            p.drawText(tag, Qt.AlignCenter, label)
        p.restore()

    # ------------------------------------------------------------ marks

    def _paint_mark(self, p: QPainter, m: dict) -> None:
        fade = max(0.0, min(1.0, (m["until"] - time.monotonic()) / 0.5))
        p.save()
        p.setOpacity(fade)
        ink = QColor(m.get("color") or "#FFFFFF")
        shadow = QColor(0, 0, 0, 70)
        kind = m.get("kind")
        if kind == "arrow" and len(m.get("points", [])) >= 2:
            (x0, y0), (x1, y1) = m["points"][0], m["points"][-1]
            import math

            ang = math.atan2(y1 - y0, x1 - x0)
            head = [(x1 - 18 * math.cos(ang - 0.5), y1 - 18 * math.sin(ang - 0.5)),
                    (x1 - 18 * math.cos(ang + 0.5), y1 - 18 * math.sin(ang + 0.5))]
            for pen in (QPen(shadow, 8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin),
                        QPen(ink, 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)):
                p.setPen(pen)
                off = 1.5 if pen.color() == shadow else 0
                p.drawLine(QPointF(x0, y0 + off), QPointF(x1, y1 + off))
                for hx, hy in head:
                    p.drawLine(QPointF(x1, y1 + off), QPointF(hx, hy + off))
        elif kind == "circle" and m.get("box"):
            x0, y0, x1, y1 = m["box"]
            r = QRectF(x0 - 6, y0 - 6, (x1 - x0) + 12, (y1 - y0) + 12)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(shadow, 7))
            p.drawEllipse(r.translated(0, 1.5))
            p.setPen(QPen(ink if m.get("color") else QColor("#2F6FEB"), 4))
            p.drawEllipse(r)
        elif kind == "text" and m.get("text"):
            self._paint_bubble(p, m)
        p.restore()

    def _paint_bubble(self, p: QPainter, m: dict) -> None:
        """A large rounded speech bubble, the agent's words on the screen."""
        f = font(20)
        fm = QFontMetrics(f)
        max_w = min(620, self.width() - 80)
        text = m["text"]
        flags = Qt.TextWordWrap | (Qt.AlignRight if direction() == Qt.RightToLeft else Qt.AlignLeft)
        br = fm.boundingRect(0, 0, int(max_w), 2000, flags, text)
        w, h = br.width() + 48, br.height() + 30
        x, y = m.get("at") or ((self.width() - w) / 2, 120)
        x = max(20, min(x, self.width() - w - 20))
        y = max(20, min(y, self.height() - h - 20))
        box = QRectF(x, y, w, h)
        bg = QColor(m.get("color") or "#FFFFFF")
        fg = QColor(m.get("text_color") or ("#0B0D12" if bg.lightnessF() > 0.55 else "#FFFFFF"))
        p.setPen(Qt.NoPen)
        for i in range(8):  # soft shadow
            c = QColor(0, 0, 0, 7)
            p.setBrush(c)
            g = 10 - i
            p.drawRoundedRect(box.adjusted(-g, -g + 6, g, g + 6), 24 + g, 24 + g)
        p.setBrush(bg)
        p.drawRoundedRect(box, 24, 24)
        p.setFont(f)
        p.setPen(fg)
        p.drawText(box.adjusted(24, 15, -24, -15), flags, text)
