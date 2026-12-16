"""Writes packaging/freefall.ico from the app icon (run when the icon changes)."""

import io
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from freefall.ui.icon import app_icon  # noqa: E402

app = QApplication([])
buf = QBuffer()
buf.open(QIODevice.WriteOnly)
app_icon(256).pixmap(256, 256).toImage().save(buf, "PNG")
img = Image.open(io.BytesIO(bytes(buf.data())))
out = os.path.join(os.path.dirname(__file__), "freefall.ico")
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(out)
