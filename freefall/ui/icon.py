"""Programmatically drawn app icon (no image assets needed)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap


def app_icon(size: int = 256) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0, QColor("#0a84ff"))
    grad.setColorAt(1, QColor("#bf5af2"))
    p.setBrush(grad)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
    # a falling streak: three descending chevrons
    p.setBrush(QColor(255, 255, 255, 235))
    s = size
    for i, alpha in enumerate((90, 160, 245)):
        c = QColor(255, 255, 255, alpha)
        p.setBrush(c)
        y = s * (0.22 + 0.2 * i)
        path = QPainterPath()
        path.moveTo(QPointF(s * 0.28, y))
        path.lineTo(QPointF(s * 0.5, y + s * 0.16))
        path.lineTo(QPointF(s * 0.72, y))
        path.lineTo(QPointF(s * 0.72, y + s * 0.08))
        path.lineTo(QPointF(s * 0.5, y + s * 0.24))
        path.lineTo(QPointF(s * 0.28, y + s * 0.08))
        path.closeSubpath()
        p.drawPath(path)
    p.end()
    return QIcon(pm)
