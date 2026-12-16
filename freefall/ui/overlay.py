"""The floating command bar and its state cards (Figma: FreeFall / Command bar)."""

from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLayout,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..speed import SPEEDS
from . import icons
from .strings import direction, tr
from .theme import STATE_BLOOM, css, current, font, manager
from .widgets import (
    Chip,
    Headline,
    IconLabel,
    Label,
    PillButton,
    RoundButton,
    SlideToAct,
    StatusOrb,
    Surface,
    VoiceBars,
    group,
    paint_shadows,
    soft_shadow,
    themed,
)

BAR_W, CARD_W = 730, 730
ORB_ICON = {"idle": "mic", "listening": "wave", "thinking": "loader", "acting": "loader",
            "confirming": "alert", "paused": "pause", "done": "check", "error": "alert"}




class SpeedChip(RoundButton):
    """Pill in the capsule: bolt + speed name + chevron; opens a menu."""

    def __init__(self, speed: str, parent=None):
        super().__init__("bolt", 44, 14, "control", parent)
        self.speed = speed
        self.setFont(font(14, QFont.Medium))
        self._refit()

    def set_speed(self, key: str):
        self.speed = key
        self._refit()

    def _refit(self):
        from PySide6.QtGui import QFontMetrics

        self.setFixedWidth(QFontMetrics(self.font()).horizontalAdvance(tr("speed." + self.speed)) + 58)
        self.update()

    def paintEvent(self, _):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter

        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.NoPen)
        p.setBrush(t.bg_control if not self._hover else (t.bg_control.lighter(110) if t.dark else t.bg_control.darker(104)))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        rtl = self.layoutDirection() == Qt.RightToLeft
        cy = r.center().y()
        bolt = QRectF((r.right() - 24) if rtl else (r.left() + 10), cy - 7, 14, 14)
        chev = QRectF((r.left() + 10) if rtl else (r.right() - 24), cy - 7, 14, 14)
        icons.draw(p, "bolt", t.brand, bolt)
        icons.draw(p, "chev", t.icon_primary, chev)
        p.setFont(self.font())
        p.setPen(t.text_primary)
        p.drawText(r.adjusted(28, 0, -28, 0), Qt.AlignCenter, tr("speed." + self.speed))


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
    resume_clicked = Signal()
    retry_clicked = Signal()

    def __init__(self, speed: str = "default"):
        super().__init__(None)
        self.setWindowTitle("FreeFall")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setLayoutDirection(direction())
        self.state = "idle"
        self._mic_on = False
        self._reply = ""
        self._request = ""
        self._steps: list[str] = []
        self._task_started = 0.0
        self._listening_text = ""

        root = QVBoxLayout(self)
        root.setSizeConstraint(QLayout.SetFixedSize)  # the window always fits its content
        root.setContentsMargins(28, 16, 28, 36)  # room for soft shadows
        root.setSpacing(10)

        # ---------------- bar ----------------
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.capsule = Surface("capsule", 30)
        self.capsule.setFixedSize(BAR_W - 70, 60)
        soft_shadow(self.capsule, 32, 12, 36)
        cap = QHBoxLayout(self.capsule)
        cap.setContentsMargins(8, 8, 8, 8)
        cap.setSpacing(10)
        self.orb = StatusOrb(44)
        cap.addWidget(self.orb)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = Label("FreeFall", 12, QFont.Medium, "secondary")
        self.input = QLineEdit()
        self.input.setFont(font(15))
        self.input.setFrame(False)
        self.input.returnPressed.connect(self._submit)
        themed(self.input, self._restyle_input)
        col.addWidget(self.title)
        col.addWidget(self.input)
        cap.addLayout(col, 1)
        self.attach = RoundButton("clip", 44, 18)
        self.attach.setToolTip(tr("tip.attach"))
        self.attach.clicked.connect(self._pick_files)
        cap.addWidget(self.attach)
        self.speed = SpeedChip(speed)
        self.speed.setToolTip(tr("tip.speed"))
        self.speed.clicked.connect(self._speed_menu)
        cap.addWidget(self.speed)
        self.more = RoundButton("more", 44, 18)
        self.more.setToolTip(tr("tip.more"))
        self.more.clicked.connect(self._more_menu)
        cap.addWidget(self.more)
        self.stop = RoundButton("stop", 44, 16)
        self.stop.setToolTip(tr("tip.stop"))
        self.stop.clicked.connect(self.stop_clicked)
        cap.addWidget(self.stop)
        self.fab = RoundButton("mic", 60, 24, "fab")
        self.fab.setToolTip(tr("tip.mic"))
        soft_shadow(self.fab, 24, 10, 40)
        self.fab.clicked.connect(lambda: self.mic_toggled.emit(not self._mic_on))
        bar.addWidget(self.capsule)
        bar.addWidget(self.fab)
        root.addLayout(bar)

        # ---------------- attached files ----------------
        self.files: list[str] = []
        self.files_row = QWidget()
        self.files_lay = QHBoxLayout(self.files_row)
        self.files_lay.setContentsMargins(12, 0, 12, 0)
        self.files_lay.setSpacing(6)
        root.addWidget(self.files_row)
        self.files_row.hide()
        self.setAcceptDrops(True)
        self.input.installEventFilter(self)

        # ---------------- card ----------------
        self.card = Surface("card", 28)
        self.card.setFixedWidth(CARD_W)
        soft_shadow(self.card, 32, 12, 28)
        self.card_lay = QVBoxLayout(self.card)
        self.card_lay.setContentsMargins(20, 20, 20, 20)
        self.card_lay.setSpacing(16)
        root.addWidget(self.card, 0, Qt.AlignHCenter)
        self.card.hide()

        manager().changed.connect(lambda _t: self.update())
        self.set_state("idle")

    def paintEvent(self, _):
        from PySide6.QtGui import QPainter

        paint_shadows(self, QPainter(self))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.update()  # the window resizes with its content: repaint all of it

    # ------------------------------------------------------------ helpers

    def _restyle_input(self):
        t = current()
        self.input.setStyleSheet(
            f"QLineEdit {{ background:transparent; border:none; color:{css(t.text_primary)};"
            f" selection-background-color:{css(t.brand)}; padding:0; }}")
        pal = self.input.palette()
        from PySide6.QtGui import QPalette

        pal.setColor(QPalette.PlaceholderText, t.text_muted if self.state == "idle" else t.text_primary)
        self.input.setPalette(pal)

    def _submit(self):
        text = self.input.text().strip()
        if text or self.files:
            self.input.clear()
            self.submitted.emit(text)

    # ------------------------------------------------------------ files

    def add_files(self, paths: list[str]) -> None:
        import os

        for p in paths:
            if p and os.path.isfile(p) and p not in self.files:
                self.files.append(p)
        self._render_files()

    def take_files(self) -> list[str]:
        files, self.files = self.files, []
        self._render_files()
        return files

    def _remove_file(self, path: str) -> None:
        if path in self.files:
            self.files.remove(path)
        self._render_files()

    def _render_files(self) -> None:
        import os

        while self.files_lay.count():
            it = self.files_lay.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().setParent(None)
        for p in self.files[:6]:
            name = os.path.basename(p)
            chip = PillButton("✕  " + (name if len(name) <= 28 else name[:25] + "…"), False, 30)
            chip.setFont(font(12, QFont.Medium))
            chip.setToolTip(p)
            chip.clicked.connect(lambda _=False, path=p: self._remove_file(path))
            self.files_lay.addWidget(chip)
        if len(self.files) > 6:
            self.files_lay.addWidget(Chip(f"+{len(self.files) - 6}", "control"))
        self.files_lay.addStretch(1)
        self.files_row.setVisible(bool(self.files))
        self.adjustSize()
        self.update()

    def _pick_files(self):
        from PySide6.QtWidgets import QFileDialog

        paths, _ = QFileDialog.getOpenFileNames(self, tr("tip.attach"))
        if paths:
            self.add_files(paths)
            self.focus_input()

    def _paste_clipboard_files(self) -> bool:
        """Ctrl+V with an image or copied files on the clipboard attaches them."""
        from PySide6.QtWidgets import QApplication

        md = QApplication.clipboard().mimeData()
        if md is None:
            return False
        if md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            if paths:
                self.add_files(paths)
                return True
        if md.hasImage() and not md.hasText():
            import os
            import tempfile
            import time

            img = QApplication.clipboard().image()
            if img.isNull():
                return False
            folder = os.path.join(tempfile.gettempdir(), "FreeFall-attachments")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, time.strftime("pasted-%Y%m%d-%H%M%S.png"))
            if img.save(path, "PNG"):
                self.add_files([path])
                return True
        return False

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeySequence

        if obj is self.input and e.type() == QEvent.KeyPress and e.matches(QKeySequence.Paste):
            if self._paste_clipboard_files():
                return True
        return super().eventFilter(obj, e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()
        self.focus_input()

    def _speed_menu(self):
        m = QMenu(self)
        m.setLayoutDirection(direction())
        for key in SPEEDS:
            a = m.addAction(tr("speed." + key))
            a.setCheckable(True)
            a.setChecked(key == self.speed.speed)
            a.triggered.connect(lambda _=False, k=key: self._pick_speed(k))
        m.exec(self.speed.mapToGlobal(QPoint(0, self.speed.height())))

    def _pick_speed(self, key: str):
        self.speed.set_speed(key)
        self.speed_changed.emit(key)

    def _more_menu(self):
        m = QMenu(self)
        m.setLayoutDirection(direction())
        m.addAction(tr("menu.new"), self.new_clicked.emit)
        m.addAction(tr("menu.settings"), self.settings_clicked.emit)
        m.addSeparator()
        m.addAction(tr("menu.hide"), self.hide_clicked.emit)
        m.exec(self.more.mapToGlobal(QPoint(0, self.more.height())))

    def _clear_card(self):
        while self.card_lay.count():
            item = self.card_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._drop_layout(item.layout())

    def _drop_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                w = it.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif it.layout():
                self._drop_layout(it.layout())

    def _show_card(self, widgets: list):
        self._clear_card()
        for w in widgets:
            if isinstance(w, QWidget):
                self.card_lay.addWidget(w)
            else:
                self.card_lay.addLayout(w)
        self.card.show()
        self.card_lay.activate()
        self.card.adjustSize()
        self.layout().activate()
        self.adjustSize()

    def _hide_card(self):
        self._clear_card()
        self.card.hide()
        self.adjustSize()

    def _actions(self, primary: tuple[str, object], secondary: Optional[tuple[str, object]] = None) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        p = PillButton(primary[0], True, 52)
        p.clicked.connect(primary[1])
        row.addWidget(p, 1)
        if secondary:
            s = PillButton(secondary[0], False, 52)
            s.clicked.connect(secondary[1])
            s.setMinimumWidth(140)
            row.addWidget(s)
        return row

    @staticmethod
    def _fit(label, width: int):
        """Word-wrapped labels need a known width to report the right height."""
        label.setFixedWidth(width)
        label.setMinimumHeight(label.heightForWidth(width))
        return label

    def _kpi(self, number: str, unit: str) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        n = Label(number, 44, QFont.Light)
        lay.addWidget(n, 0, Qt.AlignBottom)
        lay.addWidget(Label(unit, 15, role="secondary"), 0, Qt.AlignBottom)
        return w

    # ------------------------------------------------------------ public API

    def place(self, screen) -> None:
        g = screen.availableGeometry()
        self.adjustSize()
        self.move(g.x() + (g.width() - self.width()) // 2, g.y() - 4)

    def set_mic(self, on: bool) -> None:
        self._mic_on = on
        self.fab.set_role("brand" if on else "fab")
        if self.state == "idle":
            self.set_state("listening" if on else "idle")

    def set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self.orb.set_state(STATE_BLOOM.get(state, "idle"), ORB_ICON.get(state, "mic"))
        working = state in ("thinking", "acting", "paused", "confirming")
        self.stop.setEnabled(working)
        self.stop.update()
        title = tr("title." + state) if state != "idle" else "FreeFall"
        if state == "acting" and self._steps:
            title = f"{tr('title.acting')} · {len(self._steps)}"
        self.title.setText(title)
        if state in ("idle", "listening") and not detail:
            self.input.setPlaceholderText(tr("placeholder"))
        elif detail:
            self.input.setPlaceholderText(detail)
        self._restyle_input()
        if state == "thinking" and not self._steps:
            self._task_started = time.monotonic()
        if state == "acting":
            self._show_working()
        elif state == "paused":
            self._show_card([
                self._fit(Headline(tr("paused.lead"), tr("paused.bold"), 22), CARD_W - 40),
                self._actions((tr("paused.resume"), self.resume_clicked.emit), (tr("paused.new"), self.focus_input)),
            ])
        elif state == "error":
            msg = detail or ""
            head = QHBoxLayout()
            chip = Chip(tr("error.chip"), "error")
            head.addWidget(self._fit(Headline(tr("error.lead"), "", 22), CARD_W - 52 - chip.sizeHint().width()), 1)
            head.addWidget(chip, 0, Qt.AlignTop)
            items = [head]
            if msg:
                items.append(self._fit(Label(msg, 14, role="secondary", wrap=True), CARD_W - 40))
            items.append(self._actions((tr("error.retry"), self.retry_clicked.emit), (tr("error.close"), self._dismiss)))
            self._show_card(items)
        elif state in ("idle", "listening") and self.card.isVisible() and not self._listening_text:
            self._hide_card()
        elif state == "thinking":
            self._hide_card()
        self.adjustSize()

    def show_user(self, text: str) -> None:
        self._request = text
        self._steps = []
        self._reply = ""
        self._listening_text = ""
        self._task_started = time.monotonic()

    def show_listening(self, text: str = "") -> None:
        """Live transcript card (shown while the user speaks)."""
        self._listening_text = text
        if text:
            self.input.setPlaceholderText(text)
        self.voice_bars = VoiceBars()
        quote = Label(f"״{text}״" if text and direction() == Qt.RightToLeft else (f"“{text}”" if text else ""),
                      20, QFont.DemiBold, wrap=True)
        self._fit(quote, CARD_W - 40)
        items = [quote] if text else []
        items += [self.voice_bars, Label(tr("listening.hint"), 12, role="secondary")]
        bars_row = QHBoxLayout()
        self._show_card(items)
        self.card_lay.setAlignment(self.voice_bars, Qt.AlignLeading)

    def set_level(self, level: float) -> None:
        self.orb.update()
        bars = getattr(self, "voice_bars", None)
        try:
            if bars is not None:
                bars.set_level(level)
        except RuntimeError:
            self.voice_bars = None

    def show_detail(self, text: str) -> None:
        """Live progress text: current action or a progress note."""
        if not text:
            return
        if self.state in ("thinking", "acting"):
            self.input.setPlaceholderText(text)
        elif self.state in ("idle", "listening"):
            self._show_card([Label(text, 14, role="secondary", wrap=True)])

    def add_step(self, description: str) -> None:
        self._steps.append(description)
        self.input.setPlaceholderText(description)
        if self.state == "acting":
            self.title.setText(f"{tr('title.acting')} · {len(self._steps)}")
            self._show_working()

    def _show_working(self):
        recent = self._steps[-5:]
        rows = []
        for i, s in enumerate(recent):
            now = i == len(recent) - 1
            r = Surface("row" if now else "group", 14)
            r.role = "row" if now else "group"
            lay = QHBoxLayout(r)
            lay.setContentsMargins(12, 10, 12, 10)
            lay.setSpacing(10)
            lay.addWidget(IconLabel("loader" if now else "check", "brand" if now else "success", 18))
            lay.addWidget(Label(s, 15, QFont.DemiBold if now else QFont.Normal, "primary" if now else "secondary"), 1)
            if now:
                lay.addWidget(Chip("עכשיו" if direction() == Qt.RightToLeft else "Now", "brand"))
            rows.append(r)
        head = QHBoxLayout()
        lead = (self._request[:60] + "…") if len(self._request) > 60 else self._request
        kpi = self._kpi(str(len(self._steps)), tr("working.steps"))
        head.addWidget(self._fit(Headline(lead, tr("working.lead"), 22), CARD_W - 52 - kpi.sizeHint().width()), 1)
        head.addWidget(kpi, 0, Qt.AlignTop)
        items = [head]
        if rows:
            items.append(group(rows))
        self._show_card(items)

    def append_reply(self, delta: str) -> None:
        self._reply += delta

    def show_reply(self, text: str, steps: Optional[int] = None, seconds: Optional[float] = None) -> None:
        self._reply = text
        self._listening_text = ""
        if not text:
            self._hide_card()
            return
        self.input.setPlaceholderText(text.splitlines()[0][:80])
        items = [self._fit(Headline(tr("done.lead"), text, 22), CARD_W - 40)]
        if steps or seconds:
            stats = QHBoxLayout()
            stats.setSpacing(36)
            if seconds is not None:
                stats.addWidget(self._kpi(f"{seconds:.1f}", tr("done.sec")))
            if steps:
                stats.addWidget(self._kpi(str(steps), tr("done.steps")))
            stats.addStretch(1)
            items.append(stats)
        items.append(self._actions((tr("done.new"), self._new_request), (tr("done.close"), self._dismiss)))
        self._show_card(items)

    def show_confirm(self, summary: str) -> None:
        self.input.setPlaceholderText(summary)
        head = QHBoxLayout()
        chip = Chip(tr("confirm.chip"), "attention")
        head.addWidget(self._fit(Headline(tr("confirm.lead"), summary, 22), CARD_W - 52 - chip.sizeHint().width()), 1)
        head.addWidget(chip, 0, Qt.AlignTop)
        slider = SlideToAct(tr("confirm.slide"))
        slider.confirmed.connect(self.approve_clicked.emit)
        deny = PillButton(tr("confirm.deny"), False, 44)
        deny.clicked.connect(self.deny_clicked.emit)
        foot = QHBoxLayout()
        foot.addWidget(Label(tr("confirm.hint"), 12, role="secondary"), 1)
        foot.addWidget(deny)
        self._show_card([head, slider, foot])

    def focus_input(self) -> None:
        self.raise_()
        self.activateWindow()
        self.input.setFocus(Qt.OtherFocusReason)

    def _new_request(self):
        self._hide_card()
        self.new_clicked.emit()
        self.focus_input()

    def _dismiss(self):
        self._hide_card()
        self.set_state("listening" if self._mic_on else "idle")

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            if self.stop.isEnabled():
                self.stop_clicked.emit()
            else:
                self.hide_clicked.emit()
            return
        super().keyPressEvent(e)
