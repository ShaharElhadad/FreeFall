"""Small widgets from the FreeFall design. Each paints from the active theme."""

from __future__ import annotations

import math
import random
from typing import Callable, Optional

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import BLOOMS, ON_BLOOM, VOICE_GRADIENT, css, current, font, manager


def themed(widget: QWidget, fn: Callable[[], None]) -> None:
    """Run `fn` now and whenever the theme changes (while the widget lives)."""
    fn()
    manager().changed.connect(lambda _t: fn() if _alive(widget) else None)


def _alive(w: QWidget) -> bool:
    try:
        w.objectName()
        return True
    except RuntimeError:
        return False


class Label(QLabel):
    """Text in a theme colour role: primary | secondary | muted | brand | on_brand."""

    def __init__(self, text: str = "", size: float = 14, weight=QFont.Normal, role: str = "primary",
                 wrap: bool = False, parent=None):
        super().__init__(text, parent)
        self.role = role
        self.setFont(font(size, weight))
        self.setWordWrap(wrap)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        themed(self, self.restyle)

    def restyle(self) -> None:
        t = current()
        color = {"primary": t.text_primary, "secondary": t.text_secondary, "muted": t.text_muted,
                 "brand": t.brand, "on_brand": t.on_brand}[self.role]
        self.setStyleSheet(f"color: {css(color)}; background: transparent;")


class Headline(QLabel):
    """Two-weight headline: a grey lead-in, then the point in bold ink."""

    def __init__(self, lead: str = "", bold: str = "", size: float = 22, parent=None):
        super().__init__(parent)
        self.lead, self.bold, self.size_ = lead, bold, size
        self.setWordWrap(True)
        self.setTextFormat(Qt.RichText)
        self.setFont(font(size))
        themed(self, self.restyle)

    def set_text(self, lead: str, bold: str) -> None:
        self.lead, self.bold = lead, bold
        self.restyle()

    def restyle(self) -> None:
        t = current()
        from html import escape

        lead = f'<span style="color:{css(t.text_secondary)}; font-weight:400;">{escape(self.lead)}</span>' if self.lead else ""
        bold = f'<span style="color:{css(t.text_primary)}; font-weight:600;">{escape(self.bold)}</span>' if self.bold else ""
        self.setText(f'<div style="line-height:130%;">{lead}{" " if lead and bold else ""}{bold}</div>')
        self.setStyleSheet("background: transparent;")


def soft_shadow(w: QWidget, blur: int = 32, y: int = 12, alpha: int = 40, color: Optional[QColor] = None) -> None:
    """Give `w` a soft drop shadow, painted by its top-level window (`paint_shadows`).

    QGraphicsDropShadowEffect is avoided on purpose: inside a translucent
    window on Windows it leaves stale, half-transparent regions behind when
    the content changes.
    """
    w._ff_shadow = (blur, y, alpha, color)


def paint_shadows(host: QWidget, p: QPainter, layers: int = 12) -> None:
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    for w in host.findChildren(QWidget):
        spec = getattr(w, "_ff_shadow", None)
        if not spec or not w.isVisibleTo(host):
            continue
        blur, y, alpha, color = spec if len(spec) == 4 else (*spec, None)
        if callable(color):
            color = color()
        o = w.mapTo(host, QPoint(0, 0))
        base = QRectF(o.x(), o.y() + y, w.width(), w.height())
        radius = float(getattr(w, "radius", min(w.width(), w.height()) / 2))
        step_alpha = max(1, round(alpha / layers))
        for i in range(layers):  # outermost and faintest first; they add up toward the centre
            grow = blur / 2 * (1 - i / layers)
            r = base.adjusted(-grow, -grow, grow, grow)
            path = QPainterPath()
            path.addRoundedRect(r, radius + grow, radius + grow)
            c = QColor(color) if color is not None else QColor(0, 0, 0)
            c.setAlpha(step_alpha)
            p.fillPath(path, c)


class Surface(QFrame):
    """Rounded panel painted with a theme role."""

    def __init__(self, role: str = "card", radius: float = 28, parent=None, border: bool = False):
        super().__init__(parent)
        self.role, self.radius, self.border = role, radius, border
        self.setAttribute(Qt.WA_StyledBackground, False)
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def color(self) -> QColor:
        t = current()
        return {"card": t.bg_card, "capsule": t.bg_capsule, "group": t.bg_group, "row": t.bg_row,
                "control": t.bg_control, "track": t.bg_track, "fab": t.bg_fab}[self.role]

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, self.radius, self.radius)
        p.fillPath(path, self.color())
        if self.border:
            p.setPen(QPen(current().hairline, 1))
            p.drawPath(path)


def group(rows: list[QWidget], parent=None) -> Surface:
    """Tinted group holding white rows (Neo Soft tint layering)."""
    g = Surface("group", 20, parent)
    lay = QVBoxLayout(g)
    lay.setContentsMargins(6, 6, 6, 6)
    lay.setSpacing(4)
    for r in rows:
        lay.addWidget(r)
    return g


def row(label: str, control: Optional[QWidget] = None, desc: str = "", icon: str = "") -> Surface:
    r = Surface("row", 14)
    r.setMinimumHeight(56)
    lay = QHBoxLayout(r)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(12)
    if icon:
        ic = IconLabel(icon, "brand", 20)
        lay.addWidget(ic)
    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(Label(label, 15, QFont.Medium))
    if desc:
        text.addWidget(Label(desc, 12, role="secondary", wrap=True))
    lay.addLayout(text, 1)
    if control is not None:
        control.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        lay.addWidget(control, 0, Qt.AlignVCenter)
    return r


class IconLabel(QLabel):
    def __init__(self, name: str, role: str = "primary", size: int = 18, parent=None):
        super().__init__(parent)
        self.name, self.role, self.isize = name, role, size
        self.setFixedSize(size, size)
        themed(self, self.restyle)

    def set_icon(self, name: str, role: Optional[str] = None) -> None:
        self.name = name
        if role:
            self.role = role
        self.restyle()

    def restyle(self) -> None:
        t = current()
        c = {"primary": t.icon_primary, "muted": t.icon_muted, "brand": t.brand, "on_brand": t.on_brand,
             "success": t.success, "error": t.error, "attention": t.attention}[self.role]
        self.setPixmap(icons.pixmap(self.name, c, self.isize))


class Toggle(QAbstractButton):
    """Switch. In RTL the 'on' knob sits at the right (leading) end."""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(48, 28)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"pos_", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _get(self): return self._pos
    def _set(self, v): self._pos = v; self.update()
    pos_ = Property(float, _get, _set)

    def sizeHint(self): return QSize(48, 28)

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        on = self._pos
        track = QColor(t.bg_control)
        if on > 0:
            track = QColor.fromRgbF(
                t.bg_control.redF() + (t.brand.redF() - t.bg_control.redF()) * on,
                t.bg_control.greenF() + (t.brand.greenF() - t.bg_control.greenF()) * on,
                t.bg_control.blueF() + (t.brand.blueF() - t.bg_control.blueF()) * on,
                t.bg_control.alphaF() + (1 - t.bg_control.alphaF()) * on,
            )
        p.setPen(QPen(t.hairline, 1) if on < 0.5 else Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        # "on" puts the knob at the right end (as in the design), in both directions
        x_left, x_right = r.left() + 3, r.right() - 3 - 22
        x = x_left + (x_right - x_left) * on
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(x, r.top() + 4, 22, 22))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, r.top() + 3, 22, 22))


class Segmented(QWidget):
    """Segmented control; options in reading order. Emits the selected key."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str, parent=None):
        super().__init__(parent)
        self.options, self.value = options, value
        self.setFixedHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        f = font(14, QFont.Medium)
        self._font = f
        from PySide6.QtGui import QFontMetrics

        fm = QFontMetrics(f)
        self._widths = [fm.horizontalAdvance(lbl) + 28 for _, lbl in options]
        self.setFixedWidth(sum(self._widths) + 6 + 2 * (len(options) - 1))
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def set_value(self, key: str) -> None:
        if key != self.value:
            self.value = key
            self.update()

    def _rects(self) -> list[QRectF]:
        rects, x = [], 3.0
        order = list(range(len(self.options)))
        if self.layoutDirection() == Qt.RightToLeft:
            order.reverse()  # first option at the right
        pos = {}
        for i in order:
            pos[i] = QRectF(x, 3, self._widths[i], self.height() - 6)
            x += self._widths[i] + 2
        return [pos[i] for i in range(len(self.options))]

    def mousePressEvent(self, e):
        for (key, _), r in zip(self.options, self._rects()):
            if r.contains(e.position()):
                self.set_value(key)
                self.changed.emit(key)
                return

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(t.bg_control)
        p.drawRoundedRect(QRectF(self.rect()), 12, 12)
        for (key, lbl), r in zip(self.options, self._rects()):
            active = key == self.value
            p.setPen(Qt.NoPen)
            if active:
                p.setBrush(QColor(0, 0, 0, 22))
                p.drawRoundedRect(r.translated(0, 1), 10, 10)
                p.setBrush(t.bg_row if not t.dark else QColor(255, 255, 255, 36))
                p.drawRoundedRect(r, 10, 10)
            f = QFont(self._font)
            f.setWeight(QFont.Medium if active else QFont.Normal)
            p.setFont(f)
            p.setPen(t.text_primary if active else t.text_secondary)
            p.drawText(r, Qt.AlignCenter, lbl)


class Keycap(QLabel):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        f = QFont("Segoe UI")
        f.setPixelSize(13)
        f.setWeight(QFont.Medium)
        self.setFont(f)
        self.setAlignment(Qt.AlignCenter)
        self.setFixedHeight(32)
        self.setMinimumWidth(38)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        themed(self, self.restyle)

    def restyle(self):
        t = current()
        self.setStyleSheet(
            f"QLabel {{ color:{css(t.text_primary)}; background:{css(t.bg_row)}; border:1px solid {css(t.hairline)};"
            f" border-radius:8px; padding:0 10px; }}")


def hotkey_view(combo: str) -> QWidget:
    """Key combinations are Latin and always read left to right."""
    w = QWidget()
    w.setLayoutDirection(Qt.LeftToRight)
    w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    for i, k in enumerate(p.strip() for p in combo.split("+")):
        if i:
            lay.addWidget(Label("+", 13, role="secondary"))
        lay.addWidget(Keycap(k.capitalize() if len(k) > 1 else k.upper()))
    return w


class PillButton(QAbstractButton):
    def __init__(self, text: str, primary: bool = True, height: int = 48, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.primary = primary
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(height)
        self.setFont(font(15, QFont.DemiBold))
        self._hover = False
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def sizeHint(self):
        from PySide6.QtGui import QFontMetrics

        return QSize(QFontMetrics(self.font()).horizontalAdvance(self.text()) + 48, self.height())

    def enterEvent(self, e): self._hover = True; self.update()
    def leaveEvent(self, e): self._hover = False; self.update()

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.primary:
            c = QColor(t.brand)
            if self._hover:
                c = c.lighter(108)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
        else:
            c = QColor(t.bg_secondary_button)
            if self._hover:
                c = QColor(t.bg_control)
            p.setPen(QPen(t.hairline, 1))
            p.setBrush(c)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setFont(self.font())
        p.setPen(t.on_brand if self.primary else t.text_primary)
        p.drawText(r, Qt.AlignCenter, self.text())


class RoundButton(QAbstractButton):
    """Circular control: role 'control' (stop/speed area), 'fab', or 'brand'."""

    def __init__(self, icon_name: str, size: int = 44, icon_size: int = 18, role: str = "control", parent=None):
        super().__init__(parent)
        self.icon_name, self.role, self.isize = icon_name, role, icon_size
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def set_role(self, role: str) -> None:
        self.role = role
        self.update()

    def enterEvent(self, e): self._hover = True; self.update()
    def leaveEvent(self, e): self._hover = False; self.update()

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.role == "brand":
            bg, fg = QColor(t.brand), t.on_brand
        elif self.role == "fab":
            bg, fg = QColor(t.bg_fab), t.icon_primary
        else:
            bg, fg = QColor(t.bg_control), (t.icon_primary if self.isEnabled() else t.icon_muted)
        if self._hover and self.isEnabled():
            bg = bg.lighter(110) if t.dark or self.role == "brand" else bg.darker(104)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawEllipse(r)
        s = self.isize
        icons.draw(p, self.icon_name, fg, QRectF(r.center().x() - s / 2, r.center().y() - s / 2, s, s))


def bloom_brush(kind: str, rect: QRectF) -> QLinearGradient:
    top, bottom = BLOOMS.get(kind, BLOOMS["idle"])
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0, QColor(top))
    g.setColorAt(1, QColor(bottom))
    return g


class StatusOrb(QWidget):
    """The bloom circle: its colour is the state's meaning."""

    def __init__(self, size: int = 44, parent=None):
        super().__init__(parent)
        self.kind, self.icon_name = "idle", "mic"
        self.setFixedSize(size, size)
        self._spin = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_state(self, kind: str, icon: str) -> None:
        self.kind, self.icon_name = kind, icon
        if icon == "loader":
            self._timer.start(30)
        else:
            self._timer.stop()
            self._spin = 0.0
        self.update()

    def _tick(self):
        self._spin = (self._spin + 9) % 360
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(bloom_brush(self.kind, r))
        p.drawEllipse(r)
        hl = QRadialGradient(r.center(), r.width() / 2)
        hl.setColorAt(0, QColor(255, 255, 255, 90))
        hl.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(hl)
        p.drawEllipse(r)
        p.setPen(QPen(QColor(255, 255, 255, 140), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(r.adjusted(0.5, 0.5, -0.5, -0.5))
        s = 18
        ir = QRectF(r.center().x() - s / 2, r.center().y() - s / 2, s, s)
        if self._spin:
            p.translate(r.center())
            p.rotate(self._spin)
            p.translate(-r.center())
        icons.draw(p, self.icon_name, QColor(ON_BLOOM.get(self.kind, "#FFFFFF")), ir)


class VoiceBars(QWidget):
    """13 capsule bars in the brand gradient (the Neo Soft listening card)."""

    BASE = [10, 18, 26, 14, 30, 22, 12, 28, 16, 24, 10, 20, 8]

    def __init__(self, parent=None, animate: bool = True):
        super().__init__(parent)
        self.setFixedSize(len(self.BASE) * 11 - 5, 34)
        self.level = 0.0
        self._phase = 0.0
        self._animate = animate
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        if animate:
            self._timer.start(40)

    def set_level(self, level: float) -> None:
        self.level = max(self.level * 0.6, min(level * 2.2, 1.0))

    def _tick(self):
        self._phase += 0.35
        self.level *= 0.9
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        cy = self.height() / 2
        for i, h in enumerate(self.BASE):
            k = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(self._phase + i * 0.9)) if self._animate else 1.0
            amp = max(self.level, 0.8)  # at rest: the design's bar shape, gently moving
            hh = max(6.0, h * (0.45 + 0.55 * amp) * k) if self._animate else float(h)
            x = i * 11
            r = QRectF(x, cy - hh / 2, 6, hh)
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, QColor(VOICE_GRADIENT[0]))
            g.setColorAt(1, QColor(VOICE_GRADIENT[1]))
            p.setBrush(g)
            p.drawRoundedRect(r, 3, 3)


class Chip(QLabel):
    def __init__(self, text: str, role: str = "brand", parent=None):
        super().__init__(text, parent)
        self.role = role
        self.setFont(font(13, QFont.DemiBold))
        self.setFixedHeight(28)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        themed(self, self.restyle)

    def restyle(self):
        t = current()
        bg = {"brand": t.brand, "attention": t.attention, "success": t.success, "error": t.error, "control": t.bg_control}[self.role]
        fg = t.text_primary if self.role == "control" else t.on_brand
        self.setStyleSheet(f"QLabel {{ color:{css(fg)}; background:{css(bg)}; border-radius:14px; padding:0 10px; }}")


class SlideToAct(QWidget):
    """Slide the knob across to confirm. RTL: the knob starts at the right."""

    confirmed = Signal()

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.text = text
        self.setFixedHeight(64)
        self.setMinimumWidth(320)
        self._drag: Optional[float] = None
        self._offset = 0.0  # 0 .. travel
        self.setCursor(Qt.OpenHandCursor)
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def reset(self):
        self._offset = 0.0
        self._drag = None
        self.update()

    def _rtl(self) -> bool:
        return self.layoutDirection() == Qt.RightToLeft

    def _travel(self) -> float:
        return self.width() - 12 - 52

    def _knob(self) -> QRectF:
        if self._rtl():
            x = self.width() - 6 - 52 - self._offset
        else:
            x = 6 + self._offset
        return QRectF(x, 6, 52, 52)

    def mousePressEvent(self, e):
        if self._knob().contains(e.position()):
            self._drag = e.position().x()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._drag is None:
            return
        dx = e.position().x() - self._drag
        self._offset = min(max(-dx if self._rtl() else dx, 0.0), self._travel())
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is None:
            return
        done = self._offset >= self._travel() * 0.9
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)
        if done:
            self._offset = self._travel()
            self.update()
            self.confirmed.emit()
        else:
            self.reset()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.confirmed.emit()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(t.bg_track)
        p.drawRoundedRect(r, 32, 32)
        k = self._knob()
        # chevrons pointing in the slide direction
        cw = 16
        chev_color = QColor(t.brand)
        chev_color.setAlphaF(0.5 * (1 - self._offset / max(self._travel(), 1)))
        for i in range(3):
            if self._rtl():
                cr = QRectF(16 + i * 12, r.center().y() - cw / 2, cw, cw)
                icons.draw(p, "chevL", chev_color, cr)
            else:
                cr = QRectF(r.right() - 16 - cw - i * 12, r.center().y() - cw / 2, cw, cw)
                p.save(); p.translate(cr.center()); p.rotate(180); p.translate(-cr.center())
                icons.draw(p, "chevL", chev_color, cr); p.restore()
        p.setFont(font(16, QFont.DemiBold))
        p.setPen(t.text_primary)
        p.drawText(r, Qt.AlignCenter, self.text)
        p.setPen(Qt.NoPen)
        p.setBrush(t.brand)
        p.drawEllipse(k)
        ar = QRectF(k.center().x() - 11, k.center().y() - 11, 22, 22)
        if self._rtl():
            icons.draw(p, "arrowL", t.on_brand, ar)
        else:
            p.save(); p.translate(ar.center()); p.rotate(180); p.translate(-ar.center())
            icons.draw(p, "arrowL", t.on_brand, ar); p.restore()


class Select(QComboBox):
    def __init__(self, items: list[tuple[str, str]], value: str, width: int = 220, parent=None):
        super().__init__(parent)
        for key, label in items:
            self.addItem(label, key)
        i = self.findData(value)
        self.setCurrentIndex(i if i >= 0 else 0)
        self.setFixedSize(width, 38)
        self.setFont(font(14))
        self.setCursor(Qt.PointingHandCursor)
        themed(self, self.restyle)

    def value(self) -> str:
        return self.currentData()

    def restyle(self):
        t = current()
        arrow = icons.pixmap("chev", t.icon_muted, 16)
        import tempfile, os

        path = os.path.join(tempfile.gettempdir(), f"freefall-chev-{t.name}.png")
        if not os.path.exists(path):
            arrow.save(path)
        path = path.replace("\\", "/")
        self.setStyleSheet(
            f"QComboBox {{ color:{css(t.text_primary)}; background:{css(t.bg_row)}; border:1px solid {css(t.hairline)};"
            f" border-radius:12px; padding:0 12px; }}"
            f" QComboBox::drop-down {{ border:none; width:28px; }}"
            f" QComboBox::down-arrow {{ image:url({path}); width:16px; height:16px; }}"
            f" QComboBox QAbstractItemView {{ color:{css(t.text_primary)}; background:{css(t.bg_card)};"
            f" selection-background-color:{css(t.brand)}; selection-color:{css(t.on_brand)}; border:1px solid {css(t.hairline)};"
            f" border-radius:10px; padding:4px; outline:0; }}")


class LineField(QLineEdit):
    def __init__(self, placeholder: str = "", password: bool = False, parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        if password:
            self.setEchoMode(QLineEdit.Password)
        self.setFixedHeight(44)
        self.setFont(font(14))
        themed(self, self.restyle)

    def restyle(self):
        t = current()
        self.setStyleSheet(
            f"QLineEdit {{ color:{css(t.text_primary)}; background:{css(t.bg_row)}; border:1px solid {css(t.hairline)};"
            f" border-radius:12px; padding:0 12px; selection-background-color:{css(t.brand)}; selection-color:{css(t.on_brand)}; }}"
            f" QLineEdit:focus {{ border:1px solid {css(t.brand)}; }}")


class ProgressDashes(QWidget):
    """Step indicator: the current step is a long dash. RTL: step 1 on the right."""

    def __init__(self, total: int, parent=None):
        super().__init__(parent)
        self.total, self.step = total, 1
        self.setFixedSize(8 * (total - 1) + 28 + 6 * (total - 1), 8)
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def set_step(self, n: int):
        self.step = n
        self.update()

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        rtl = self.layoutDirection() == Qt.RightToLeft
        x = self.width() if rtl else 0
        for i in range(1, self.total + 1):
            w = 28 if i == self.step else 8
            if rtl:
                x -= w
            p.setBrush(t.brand if i <= self.step else t.hairline)
            p.drawRoundedRect(QRectF(x, 0, w, 8), 4, 4)
            x = x - 6 if rtl else x + w + 6


# ------------------------------------------------- the command pill (v2 bar)


class GlassPill(QFrame):
    """The command bar: a small glass capsule with a glowing brand rim.
    Light: pale sky glass; dark: deep ink glass."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.radius = 26.0
        self.focused = False
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        self.radius = r.height() / 2
        path = QPainterPath()
        path.addRoundedRect(r, self.radius, self.radius)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        if t.dark:
            g.setColorAt(0, QColor(40, 41, 45, 245))
            g.setColorAt(1, QColor(22, 22, 25, 245))
        else:
            g.setColorAt(0, QColor(255, 255, 255, 245))
            g.setColorAt(1, QColor(240, 243, 230, 245))
        p.fillPath(path, g)
        rim = QColor(t.brand)
        rim.setAlphaF(0.75 if self.focused else 0.5)
        p.setPen(QPen(rim, 1.6))
        p.drawPath(path)


class StopButton(QAbstractButton):
    """Round, high-contrast stop: shown only while the agent works."""

    def __init__(self, size: int = 40, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.radius = size / 2
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F5F7FA") if t.dark else QColor("#0B0D12"))
        p.drawEllipse(r)
        sq = r.width() * 0.32
        p.setBrush(QColor("#0B0D12") if t.dark else QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(r.center().x() - sq / 2, r.center().y() - sq / 2, sq, sq), 2.5, 2.5)


class IconButton(QAbstractButton):
    """A bare line icon inside the pill (mic, more); brand coloured when on."""

    def __init__(self, icon: str, size: int = 34, icon_size: int = 20, parent=None):
        super().__init__(parent)
        self.icon_name, self.isize, self.on = icon, icon_size, False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def set_on(self, on: bool) -> None:
        self.on = on
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        if self.on or self._hover:
            bg = QColor(t.brand)
            bg.setAlphaF(0.95 if self.on else 0.10)
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawEllipse(r.adjusted(1, 1, -1, -1))
        c = t.on_brand if self.on else t.icon_primary
        s = self.isize
        icons.draw(p, self.icon_name, c, QRectF(r.center().x() - s / 2, r.center().y() - s / 2, s, s))


class BrandOrb(QWidget):
    """FreeFall's "ff" mark with a halo in the state's colour; the halo breathes
    while FreeFall listens or works. (Where Skydive shows its icon, FreeFall shows its own.)"""

    LIVE = {"ai", "attention"}

    def __init__(self, size: int = 22, parent=None):
        super().__init__(parent)
        self.kind = "idle"
        self.mark = size
        self.setFixedSize(size + 10, size + 10)  # room for the halo
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._pm = None

    def set_state(self, kind: str, icon: str = "") -> None:
        self.kind = kind
        if kind in self.LIVE:
            self._timer.start(33)
        else:
            self._timer.stop()
        self.update()

    def _tick(self):
        self._phase = (self._phase + 0.06) % (2 * math.pi)
        self.update()

    def paintEvent(self, _):
        from pathlib import Path

        from PySide6.QtGui import QPixmap

        if self._pm is None:
            self._pm = QPixmap(str(Path(__file__).resolve().parent.parent / "assets" / "logo" / "mark-white.png"))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        full = QRectF(self.rect())
        c = full.center()
        # halo in the state's colour, around the circle
        halo = QColor(BLOOMS.get(self.kind, BLOOMS["idle"])[1])
        breathe = (math.sin(self._phase) + 1) / 2 if self.kind in self.LIVE else 0.35
        g = QRadialGradient(c, full.width() / 2)
        h0 = QColor(halo); h0.setAlphaF(0.30 + 0.45 * breathe)
        h1 = QColor(halo); h1.setAlphaF(0.0)
        g.setColorAt(0.62, h0)
        g.setColorAt(1.0, h1)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(full)
        # the whole circle in the logo's ink, the white ff mark large inside it
        m = self.mark
        circle = QRectF(c.x() - m / 2, c.y() - m / 2, m, m)
        p.setBrush(QColor("#121214"))
        p.drawEllipse(circle)
        inner = m * 0.86
        p.drawPixmap(QRectF(c.x() - inner / 2, c.y() - inner / 2 + 0.5, inner, inner).toRect(), self._pm)


class MiniStop(QAbstractButton):
    """The small stop inside the presence label."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(20, 20)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F5F7FA") if t.dark else QColor("#2A2E36"))
        p.drawEllipse(r)
        sq = r.width() * 0.36
        p.setBrush(QColor("#0B0D12") if t.dark else QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(r.center().x() - sq / 2, r.center().y() - sq / 2, sq, sq), 1.5, 1.5)


class _PresenceChip(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)  # the same room on both sides, in either direction
        lay.setSpacing(8)
        self.label = Label("", 12, QFont.Medium, "primary")
        self.label.setAlignment(Qt.AlignCenter)
        self.stop = MiniStop()
        lay.addWidget(self.label, 0, Qt.AlignVCenter)
        lay.addWidget(self.stop, 0, Qt.AlignVCenter)
        self.setFixedHeight(28)
        manager().changed.connect(lambda _t: self.update() if _alive(self) else None)

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bg = QColor(28, 34, 46, 225) if t.dark else QColor(255, 255, 255, 215)
        p.setPen(QPen(QColor(255, 255, 255, 30) if t.dark else QColor(0, 0, 0, 22), 1))
        p.setBrush(bg)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)


class Presence(QWidget):
    """FreeFall floating under the top of the screen: its mark, and below it a small
    label ("Listening", "Clicking Send") with a stop button, like a voice session."""

    stop_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.orb = BrandOrb(32)
        v.addWidget(self.orb, 0, Qt.AlignHCenter)
        self.chip = _PresenceChip()
        v.addWidget(self.chip, 0, Qt.AlignHCenter)
        self.label = self.chip.label
        self.chip.stop.clicked.connect(self.stop_clicked)
        self.radius = 18.0

    def set(self, kind: str, icon: str, text: str, stop: bool = True) -> None:
        self.orb.set_state(kind, icon)
        self.label.setText(text if len(text) <= 60 else text[:59] + "…")
        self.chip.stop.setVisible(stop)
        # size the chip to its text now, then centre the mark and the chip on one axis
        self.label.adjustSize()
        self.chip.layout().activate()
        self.chip.setFixedWidth(self.chip.sizeHint().width())
        self.setFixedWidth(max(self.chip.width(), self.orb.width()))
        self.layout().activate()
