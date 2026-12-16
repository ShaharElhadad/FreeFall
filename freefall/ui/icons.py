"""Line icons drawn from small SVG paths, tinted at render time."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    "mic": '<rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="3"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "arrowL": '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    "chevL": '<path d="M15 6l-6 6 6 6"/>',
    "chev": '<path d="M7 10l5 5 5-5"/>',
    "pause": '<path d="M9 6v12M15 6v12"/>',
    "alert": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.6v.1"/>',
    "dot": '<circle cx="12" cy="12" r="5"/>',
    "ring": '<circle cx="12" cy="12" r="7"/>',
    "bolt": '<path d="M13.5 2.5L5 13.5h6l-1 8 8.5-11h-6z"/>',
    "loader": '<path d="M12 3a9 9 0 1 0 9 9"/>',
    "wave": ('<rect x="2" y="9" width="2.6" height="6" rx="1.3"/><rect x="6.6" y="5" width="2.6" height="14" rx="1.3"/>'
             '<rect x="11.2" y="7.5" width="2.6" height="9" rx="1.3"/><rect x="15.8" y="4" width="2.6" height="16" rx="1.3"/>'
             '<rect x="20.2" y="9.5" width="2.6" height="5" rx="1.3"/>'),
    "shield": '<path d="M12 3l7 3v5.5c0 4.2-3 7.6-7 9-4-1.4-7-4.8-7-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l8-8M16 7l3 3"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "x": '<path d="M7 7l10 10M17 7L7 17"/>',
    "minus": '<path d="M6 12h12"/>',
    "square": '<rect x="6" y="6" width="12" height="12" rx="1.5"/>',
    "sliders": '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M18 6l-2.5 2.5M8.5 15.5L6 18"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.1"/>',
    "clip": '<path d="M20.5 11.5l-8.4 8.4a5 5 0 0 1-7.1-7.1l8.4-8.4a3.3 3.3 0 0 1 4.7 4.7l-8.4 8.4a1.7 1.7 0 0 1-2.4-2.4l7.8-7.8"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
    "more": '<circle cx="6" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="18" cy="12" r="1.4"/>',
}
FILLED = {"stop", "dot", "bolt", "wave", "more"}


def svg(name: str, color: QColor, stroke: float = 2.0) -> bytes:
    hexc = color.name(QColor.HexRgb)
    op = color.alphaF()
    if name in FILLED:
        attrs = f'fill="{hexc}" fill-opacity="{op:.3f}" stroke="none"'
    else:
        attrs = (f'fill="none" stroke="{hexc}" stroke-opacity="{op:.3f}" stroke-width="{stroke}" '
                 'stroke-linecap="round" stroke-linejoin="round"')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" {attrs}>'
            f'{PATHS[name]}</svg>').encode()


@lru_cache(maxsize=512)
def _pixmap(name: str, rgba: int, size: int, dpr: float, stroke: float) -> QPixmap:
    color = QColor.fromRgba(rgba)
    pm = QPixmap(round(size * dpr), round(size * dpr))
    pm.fill(Qt.transparent)
    r = QSvgRenderer(QByteArray(svg(name, color, stroke)))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p, QRectF(0, 0, pm.width(), pm.height()))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def pixmap(name: str, color: QColor, size: int = 20, stroke: float = 2.0) -> QPixmap:
    app = QGuiApplication.instance()
    dpr = app.devicePixelRatio() if app else 1.0
    return _pixmap(name, color.rgba(), size, max(dpr, 2.0), stroke)


def icon(name: str, color: QColor, size: int = 20) -> QIcon:
    return QIcon(pixmap(name, color, size))


def draw(p: QPainter, name: str, color: QColor, rect: QRectF, stroke: float = 2.0) -> None:
    QSvgRenderer(QByteArray(svg(name, color, stroke))).render(p, rect)
