"""Render docs/preview.png (README) and docs/social-preview.png (GitHub social preview) from FreeFall's real UI components.

    QT_QPA_PLATFORM=offscreen python packaging/make_preview.py
"""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QImage, QPainter, QColor, QLinearGradient, QPainterPath, QPen, QFont, QPixmap, QRadialGradient
app = QApplication([])
from freefall.ui import strings, theme
strings.set_language("en")
theme.manager().set_setting("light")
from freefall.ui.theme import font, LIME, INK
from freefall.ui.overlay import Overlay
from freefall.ui.glow import ScreenGlow
from freefall.geometry import Rect

OUT = sys.argv[1] if len(sys.argv) > 1 else "docs"  # python packaging/make_preview.py
W, H = 1600, 900

def rr(p, r, rad, brush, pen=None):
    path = QPainterPath(); path.addRoundedRect(r, rad, rad)
    p.setPen(pen or Qt.NoPen); p.setBrush(brush); p.drawPath(path)

def scene() -> QImage:
    img = QImage(W * 2, H * 2, QImage.Format_ARGB32_Premultiplied); img.setDevicePixelRatio(2)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing)
    # wallpaper: soft neutral with a lime haze
    g = QLinearGradient(0, 0, W, H); g.setColorAt(0, QColor("#E9EBE4")); g.setColorAt(1, QColor("#CFD3C7"))
    p.fillRect(QRectF(0, 0, W, H), g)
    halo = QRadialGradient(QPointF(W * 0.82, H * 0.85), 700); halo.setColorAt(0, QColor(198, 244, 50, 70)); halo.setColorAt(1, QColor(198, 244, 50, 0))
    p.fillRect(QRectF(0, 0, W, H), halo)
    # an email window
    win = QRectF(260, 190, 1080, 620)
    for i in range(10):
        rr(p, win.adjusted(-i * 2, -i + 6, i * 2, i * 2 + 6), 18 + i * 2, QColor(0, 0, 0, 5))
    rr(p, win, 18, QColor("#FFFFFF"))
    top = QRectF(win.left(), win.top(), win.width(), 56)
    wp = QPainterPath(); wp.addRoundedRect(win, 18, 18)
    p.save(); p.setClipPath(wp); p.fillRect(top, QColor("#F4F5F1")); p.restore()
    rr(p, win, 18, Qt.NoBrush, QPen(QColor("#E2E3DE"), 1))
    for i, c in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
        p.setBrush(QColor(c)); p.drawEllipse(QPointF(win.left() + 26 + i * 22, win.top() + 28), 6, 6)
    p.setPen(QColor("#121214")); p.setFont(font(17, QFont.DemiBold)); p.drawText(QRectF(win.left() + 110, top.top(), 400, 56), Qt.AlignVCenter, "New message")
    rows = [("To", "dana@example.com"), ("Subject", "Lunch tomorrow?")]
    y = win.top() + 80
    for k, v in rows:
        p.setFont(font(16)); p.setPen(QColor("#8A8B90")); p.drawText(QRectF(win.left() + 36, y, 120, 44), Qt.AlignVCenter, k)
        p.setPen(QColor("#121214")); p.drawText(QRectF(win.left() + 150, y, 700, 44), Qt.AlignVCenter, v)
        y += 52; p.setPen(QPen(QColor("#ECEDE8"), 1)); p.drawLine(QPointF(win.left() + 30, y - 4), QPointF(win.right() - 30, y - 4))
    p.setPen(QColor("#121214")); p.setFont(font(17))
    p.drawText(QRectF(win.left() + 36, y + 14, 1000, 120), Qt.AlignLeft | Qt.TextWordWrap,
               "Hi Dana,\n\nAre you free for lunch tomorrow around 12:30? The new place on Rothschild?\n\nAlex")
    send = QRectF(win.right() - 170, win.bottom() - 84, 130, 48)
    rr(p, send, 24, QColor("#121214")); p.setPen(QColor("#FFFFFF")); p.setFont(font(16, QFont.DemiBold)); p.drawText(send, Qt.AlignCenter, "Send")

    # FreeFall: the screen glow, its pointer on Send and its words on the screen
    glow = ScreenGlow(); glow.resize(W, H); glow._phys = Rect(0, 0, W, H); glow._dpr = 1.0
    glow.state = "acting"
    glow._cursor = (send.right() - 22, send.bottom() - 10, time.monotonic(), strings.tr("cursor.click"))
    glow._from = None
    glow.marks = [{"kind": "text", "at": (send.left() - 430, send.top() - 150), "text": "Writing to Dana about lunch. Sending it now.", "until": time.monotonic() + 60}]
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget
    glow.render(p, QPoint(0, 0), renderFlags=QWidget.RenderFlag.DrawChildren)
    # the command bar, as it looks while it works
    ov = Overlay(); ov.show(); ov._set_typing(True)
    ov.add_step("Sending the email to Dana"); ov.set_state("acting", "Email Dana and ask if she's free for lunch tomorrow")
    ov.input.setFocusPolicy(Qt.NoFocus); ov.input.clearFocus(); ov.setFocus()
    app.processEvents(); ov.adjustSize(); app.processEvents()
    pm = ov.grab()
    p.drawPixmap(QPointF((W - pm.width() / pm.devicePixelRatio()) / 2, 18), pm)
    p.end(); ov.close()
    return img

shot = scene()
shot.save(os.path.join(OUT, "preview.png"))

# GitHub social preview, 1280x640
S = QImage(1280 * 2, 640 * 2, QImage.Format_ARGB32_Premultiplied); S.setDevicePixelRatio(2)
p = QPainter(S); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
p.fillRect(QRectF(0, 0, 1280, 640), QColor(INK))
halo = QRadialGradient(QPointF(1100, 560), 620); halo.setColorAt(0, QColor(198, 244, 50, 46)); halo.setColorAt(1, QColor(198, 244, 50, 0))
p.fillRect(QRectF(0, 0, 1280, 640), halo)
icon = QPixmap("freefall/assets/logo/icon.png")
p.drawPixmap(QRectF(64, 70, 92, 92), icon, QRectF(icon.rect()))
p.setPen(QColor("#FFFFFF")); p.setFont(font(58, QFont.Bold)); p.drawText(QRectF(64, 182, 560, 80), Qt.AlignVCenter, "FreeFall")
p.setPen(QColor("#C9CAC5")); p.setFont(font(25))
p.drawText(QRectF(64, 270, 520, 110), Qt.AlignLeft | Qt.TextWordWrap, "Eyes and hands on your computer\nfor any AI agent.")
from PySide6.QtGui import QFontMetricsF
mono = QFont("DejaVu Sans Mono"); mono.setPixelSize(17)
code = QRectF(64, 404, QFontMetricsF(mono).horizontalAdvance("claude mcp add freefall -- freefall-mcp") + 36, 52)
rr(p, code, 14, QColor(255, 255, 255, 18), QPen(QColor(255, 255, 255, 30), 1))
p.setPen(QColor(LIME)); p.setFont(mono); p.drawText(code.adjusted(18, 0, 0, 0), Qt.AlignVCenter, "claude mcp add freefall -- freefall-mcp")
p.setPen(QColor("#8E8F94")); p.setFont(font(16))
p.drawText(QRectF(64, 480, 560, 30), Qt.AlignVCenter, "Claude Code · Codex · Grok Build · Antigravity · your own agent")
p.drawText(QRectF(64, 512, 560, 30), Qt.AlignVCenter, "Open source · MCP · Windows · macOS · Linux")
frame = QRectF(600, 80, 640, 360)
rr(p, frame.adjusted(-3, -3, 3, 3), 20, QColor(198, 244, 50, 60))
path = QPainterPath(); path.addRoundedRect(frame, 18, 18)
p.save(); p.setClipPath(path); p.drawImage(frame, shot); p.restore()
p.setPen(QPen(QColor(255, 255, 255, 40), 1)); p.setBrush(Qt.NoBrush); p.drawPath(path)
p.setPen(QColor("#8E8F94")); p.setFont(font(15))
p.drawText(QRectF(600, 456, 640, 30), Qt.AlignHCenter | Qt.AlignVCenter, "You see everything it does, and Esc stops it at any moment.")
p.end()
S.save(os.path.join(OUT, "social-preview.png"))
print("ok")
