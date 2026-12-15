"""The floating command bar at the top of the screen."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..speed import SPEEDS

STATE_COLORS = {
    "idle": QColor("#8e8e93"),
    "listening": QColor("#0a84ff"),
    "thinking": QColor("#bf5af2"),
    "acting": QColor("#30d158"),
    "paused": QColor("#ffd60a"),
    "confirming": QColor("#ff9f0a"),
    "done": QColor("#64d2ff"),
    "error": QColor("#ff453a"),
}

STATE_LABELS = {
    "idle": "Ready",
    "listening": "Listening…",
    "thinking": "Thinking…",
    "acting": "Working…",
    "paused": "Paused",
    "confirming": "Needs your OK",
    "done": "Done",
    "error": "Something went wrong",
}

STYLE = """
QWidget#panel { background: transparent; }
QLineEdit {
    background: transparent; border: none; color: #f2f2f7;
    font-size: 15px; padding: 4px 2px; selection-background-color: #0a84ff;
}
QLabel { color: #d1d1d6; font-size: 13px; }
QLabel#status { color: #f2f2f7; font-size: 13px; font-weight: 600; }
QLabel#detail { color: #aeaeb2; font-size: 12px; }
QLabel#reply { color: #f2f2f7; font-size: 14px; }
QLabel#user { color: #8e8e93; font-size: 12px; }
QPushButton {
    background: rgba(255,255,255,0.08); color: #f2f2f7; border: none;
    border-radius: 14px; padding: 6px 12px; font-size: 13px;
}
QPushButton:hover { background: rgba(255,255,255,0.16); }
QPushButton#stop { background: #ff453a; color: white; font-weight: 700; min-width: 28px; }
QPushButton#stop:hover { background: #ff6961; }
QPushButton#stop:disabled { background: rgba(255,255,255,0.06); color: #636366; }
QPushButton#mic[active="true"] { background: #0a84ff; }
QPushButton#approve { background: #30d158; color: #062b12; font-weight: 700; }
QPushButton#deny { background: rgba(255,69,58,0.25); color: #ff8a80; font-weight: 700; }
QComboBox {
    background: rgba(255,255,255,0.08); color: #f2f2f7; border: none;
    border-radius: 12px; padding: 4px 10px; font-size: 12px;
}
QComboBox QAbstractItemView { background: #2c2c2e; color: #f2f2f7; selection-background-color: #0a84ff; }
"""


class Orb(QWidget):
    """Animated status light; pulses with the microphone level."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(28, 28)
        self.state = "idle"
        self.level = 0.0
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)

    def set_state(self, state: str) -> None:
        self.state = state
        self.update()

    def set_level(self, level: float) -> None:
        self.level = max(self.level * 0.6, level)

    def _tick(self) -> None:
        self._phase += 0.12
        self.level *= 0.85
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = STATE_COLORS.get(self.state, STATE_COLORS["idle"])
        c = QPointF(self.width() / 2, self.height() / 2)
        busy = self.state in ("thinking", "acting", "listening", "confirming")
        pulse = (math.sin(self._phase) + 1) / 2 if busy else 0.0
        r = 7 + 3 * pulse + 5 * min(self.level * 2, 1.0)
        glow = QRadialGradient(c, r * 1.9)
        g = QColor(color)
        g.setAlpha(110)
        glow.setColorAt(0, g)
        g.setAlpha(0)
        glow.setColorAt(1, g)
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, r * 1.9, r * 1.9)
        p.setBrush(color)
        p.drawEllipse(c, r, r)


class Overlay(QWidget):
    submitted = Signal(str)
    stop_clicked = Signal()
    mic_toggled = Signal(bool)
    speed_changed = Signal(str)
    approve_clicked = Signal()
    deny_clicked = Signal()
    settings_clicked = Signal()
    new_clicked = Signal()
    hide_clicked = Signal()

    WIDTH = 720

    def __init__(self, speed: str = "default"):
        super().__init__(None)
        self.setObjectName("panel")
        self.setWindowTitle("Freefall")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(STYLE)
        self.setFixedWidth(self.WIDTH)
        self._reply_buf = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(6)

        # --- bar ------------------------------------------------------------
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.orb = Orb()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Ask Freefall to do anything…  (or just speak)")
        self.input.returnPressed.connect(self._submit)
        self.mic = QPushButton("🎙")
        self.mic.setObjectName("mic")
        self.mic.setCheckable(True)
        self.mic.setToolTip("Voice on/off")
        self.mic.toggled.connect(self._mic_toggled)
        self.speed = QComboBox()
        for key, prof in SPEEDS.items():
            self.speed.addItem(prof.label, key)
        self.speed.setCurrentIndex(max(self.speed.findData(speed), 0))
        self.speed.currentIndexChanged.connect(lambda _: self.speed_changed.emit(self.speed.currentData()))
        self.speed.setToolTip("Speed")
        self.stop = QPushButton("■")
        self.stop.setObjectName("stop")
        self.stop.setToolTip("Stop (Esc)")
        self.stop.clicked.connect(self.stop_clicked)
        self.stop.setEnabled(False)
        self.more = QPushButton("⋯")
        self.more.setToolTip("New conversation / settings")
        self.more.clicked.connect(self._more_menu)
        close = QPushButton("✕")
        close.setToolTip("Hide (ctrl+alt+space to bring back)")
        close.clicked.connect(self.hide_clicked)
        for w in (self.orb, self.input, self.mic, self.speed, self.stop, self.more, close):
            bar.addWidget(w)
        self.input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        root.addLayout(bar)

        # --- details --------------------------------------------------------
        self.status = QLabel("Ready")
        self.status.setObjectName("status")
        self.detail = QLabel("")
        self.detail.setObjectName("detail")
        self.detail.setWordWrap(True)
        self.user_line = QLabel("")
        self.user_line.setObjectName("user")
        self.user_line.setWordWrap(True)
        self.reply = QLabel("")
        self.reply.setObjectName("reply")
        self.reply.setWordWrap(True)
        self.reply.setTextInteractionFlags(Qt.TextSelectableByMouse)
        for w in (self.status, self.detail, self.user_line, self.reply):
            w.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            root.addWidget(w)

        self.confirm_box = QWidget()
        cb = QHBoxLayout(self.confirm_box)
        cb.setContentsMargins(0, 4, 0, 0)
        self.confirm_text = QLabel("")
        self.confirm_text.setWordWrap(True)
        self.confirm_text.setObjectName("reply")
        approve = QPushButton("Allow")
        approve.setObjectName("approve")
        approve.clicked.connect(self.approve_clicked)
        deny = QPushButton("Don't allow")
        deny.setObjectName("deny")
        deny.clicked.connect(self.deny_clicked)
        cb.addWidget(self.confirm_text, 1)
        cb.addWidget(deny)
        cb.addWidget(approve)
        root.addWidget(self.confirm_box)
        self.confirm_box.hide()

        self.set_state("idle")
        self._refresh_visibility()

    # ---------------------------------------------------------------- paint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 22, 22)
        p.fillPath(path, QColor(28, 28, 30, 238))
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawPath(path)

    # -------------------------------------------------------------- helpers

    def place(self, screen) -> None:
        g = screen.availableGeometry()
        self.adjustSize()
        self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 14)

    def _refresh_visibility(self) -> None:
        self.detail.setVisible(bool(self.detail.text()))
        self.user_line.setVisible(bool(self.user_line.text()))
        self.reply.setVisible(bool(self.reply.text()))
        self.adjustSize()

    def _submit(self) -> None:
        text = self.input.text().strip()
        if text:
            self.input.clear()
            self.submitted.emit(text)

    def _mic_toggled(self, on: bool) -> None:
        self.mic.setProperty("active", "true" if on else "false")
        self.mic.style().unpolish(self.mic)
        self.mic.style().polish(self.mic)
        self.mic_toggled.emit(on)

    def _more_menu(self) -> None:
        from PySide6.QtWidgets import QMenu

        m = QMenu(self)
        m.addAction("New conversation", self.new_clicked.emit)
        m.addAction("Settings…", self.settings_clicked.emit)
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    # ------------------------------------------------------------ public API

    def set_mic(self, on: bool) -> None:
        self.mic.blockSignals(True)
        self.mic.setChecked(on)
        self.mic.blockSignals(False)
        self.mic.setProperty("active", "true" if on else "false")
        self.mic.style().unpolish(self.mic)
        self.mic.style().polish(self.mic)

    def set_state(self, state: str, detail: str = "") -> None:
        self.orb.set_state(state)
        self.status.setText(STATE_LABELS.get(state, state))
        working = state in ("thinking", "acting", "paused", "confirming")
        self.stop.setEnabled(working)
        if state == "paused":
            self.detail.setText(detail or "Say “continue” or give a new instruction.")
        elif state == "error" and detail:
            self.detail.setText(detail)
        elif state in ("idle", "done"):
            self.detail.setText(detail)
        if state != "confirming":
            self.confirm_box.hide()
        self._refresh_visibility()

    def show_user(self, text: str) -> None:
        self.user_line.setText(f"You: {text}")
        self.reply.setText("")
        self._reply_buf = ""
        self._refresh_visibility()

    def show_detail(self, text: str) -> None:
        self.detail.setText(text)
        self._refresh_visibility()

    def append_reply(self, delta: str) -> None:
        self._reply_buf += delta
        self.reply.setText(self._reply_buf)
        self._refresh_visibility()

    def show_reply(self, text: str) -> None:
        self._reply_buf = text
        self.reply.setText(text)
        self.detail.setText("")
        self._refresh_visibility()

    def show_confirm(self, summary: str) -> None:
        self.confirm_text.setText(summary)
        self.confirm_box.show()
        self._refresh_visibility()

    def focus_input(self) -> None:
        self.raise_()
        self.activateWindow()
        self.input.setFocus(Qt.OtherFocusReason)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            if self.stop.isEnabled():
                self.stop_clicked.emit()
            else:
                self.hide_clicked.emit()
            return
        super().keyPressEvent(e)


def default_font() -> QFont:
    f = QFont("Segoe UI Variable")
    f.setStyleHint(QFont.SansSerif)
    return f
