"""The app icon: the FreeFall "ff" mark on a dark tile (freefall/assets/logo/icon.png)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QIcon, QPixmap

ICON = Path(__file__).resolve().parent.parent / "assets" / "logo" / "icon.png"


def app_icon(size: int = 256) -> QIcon:
    pm = QPixmap(str(ICON))
    if pm.isNull():
        return QIcon()
    return QIcon(pm)
