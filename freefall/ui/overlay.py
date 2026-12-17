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
from .strings import direction, quoted, tr
from .theme import STATE_BLOOM, css, current, font, manager
from .widgets import (
    Chip,
    GlassPill,
    Headline,
    IconButton,
    Presence,
    StopButton,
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

PILL_MIN, PILL_MAX, CARD_W = 280, 640, 600
ORB_ICON = {"idle": "mic", "listening": "wave", "thinking": "loader", "acting": "loader",
            "confirming": "alert", "paused": "pause", "done": "check", "error": "alert"}




class SpeedState:
    """The chosen model speed (picked from the pill's menu)."""

    def __init__(self, speed: str):
        self.speed = speed

    def set_speed(self, key: str) -> None:
        self.speed = key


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

        # ---------------- the pill ----------------
        bar = QHBoxLayout()
        bar.setSpacing(10)
        bar.addStretch(1)
        # an empty twin of the stop button on the other side keeps the pill on the centre line
        self._stop_twin = QWidget()
        self._stop_twin.setFixedSize(40, 40)
        self._stop_twin.hide()
        bar.addWidget(self._stop_twin)
        self.capsule = GlassPill()
        self.capsule.setFixedHeight(52)
        soft_shadow(self.capsule, 34, 6, 70, color=lambda: current().brand)
        cap = QHBoxLayout(self.capsule)
        cap.setContentsMargins(20, 6, 8, 6)
        cap.setSpacing(4)
        self.input = QLineEdit()
        self.input.setFont(font(16))
        self.input.setFrame(False)
        self.input.returnPressed.connect(self._submit)
        self.input.textChanged.connect(lambda _t: self._fit_pill())
        themed(self.input, self._restyle_input)
        cap.addWidget(self.input, 1)
        self.more = IconButton("more", 34, 18)
        self.more.setToolTip(tr("tip.more"))
        self.more.clicked.connect(self._more_menu)
        cap.addWidget(self.more)
        self.attach = IconButton("clip", 34, 18)  # also in the menu; drag and drop and Ctrl+V work too
        self.attach.setToolTip(tr("tip.attach"))
        self.attach.clicked.connect(self._pick_files)
        cap.addWidget(self.attach)
        self.attach.hide()  # in the menu; files can also be dropped on the pill or pasted
        self.fab = IconButton("mic", 36, 20)
        self.fab.setToolTip(tr("tip.mic"))
        self.fab.clicked.connect(lambda: self.mic_toggled.emit(not self._mic_on))
        cap.addWidget(self.fab)
        bar.addWidget(self.capsule)
        self.stop = StopButton(40)
        self.stop.setToolTip(tr("tip.stop"))
        self.stop.clicked.connect(self.stop_clicked)
        self.stop.hide()
        bar.addWidget(self.stop)
        bar.addStretch(1)
        root.addLayout(bar)
        self.speed = SpeedState(speed)

        # ---------------- presence: who is doing what ----------------
        self.presence = Presence()
        self.presence.stop_clicked.connect(self._presence_stop)
        self.orb = self.presence.orb
        self.title = self.presence.label
        self._typing = True  # the text pill is shown (False: a voice session, only FreeFall's mark)
        root.addWidget(self.presence, 0, Qt.AlignHCenter)
        self.presence.hide()
        self._fit_pill()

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
        self.card = Surface("card", 26)
        self.card.setFixedWidth(CARD_W)
        soft_shadow(self.card, 30, 10, 30)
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
        # The window grows and shrinks with its content (a card, a longer label): keep it
        # centred on the same point at the top of the screen, not on its left edge.
        anchor = getattr(self, "_anchor", None)
        if anchor is not None:
            cx, top = anchor
            if self.x() != cx - self.width() // 2:
                self.move(cx - self.width() // 2, top)
        self.update()  # the window resizes with its content: repaint all of it

    def _show_stop(self, on: bool) -> None:
        self.stop.setVisible(on)
        self._stop_twin.setVisible(on)

    # ------------------------------------------------------------ helpers

    def _restyle_input(self):
        t = current()
        self.input.setStyleSheet(
            f"QLineEdit {{ background:transparent; border:none; color:{css(t.text_primary)};"
            f" selection-background-color:{css(t.brand)}; selection-color:{css(t.on_brand)}; padding:0; }}")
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

    def _more_menu(self):
        m = QMenu(self)
        m.setLayoutDirection(direction())
        sp = m.addMenu(tr("tip.speed"))
        for key in SPEEDS:
            a = sp.addAction(tr("speed." + key))
            a.setCheckable(True)
            a.setChecked(key == self.speed.speed)
            a.triggered.connect(lambda _=False, k=key: self._pick_speed(k))
        m.addAction(tr("tip.attach"), self._pick_files)
        m.addSeparator()
        m.addAction(tr("menu.new"), self.new_clicked.emit)
        m.addAction(tr("menu.settings"), self.settings_clicked.emit)
        m.addSeparator()
        m.addAction(tr("menu.hide"), self.hide_clicked.emit)
        m.exec(self.more.mapToGlobal(QPoint(0, self.more.height())))

    def _pick_speed(self, key: str):
        self.speed.set_speed(key)
        self.speed_changed.emit(key)

    def _fit_pill(self):
        """The pill grows with what is typed, like a sentence being written."""
        from PySide6.QtGui import QFontMetrics

        fm = QFontMetrics(self.input.font())
        text = self.input.text() or self.input.placeholderText()
        w = fm.horizontalAdvance(text) + 28 + 34 + 36 + 24
        self.capsule.setFixedWidth(max(PILL_MIN, min(PILL_MAX, w)))
        self.adjustSize()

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
        self._anchor = (g.x() + g.width() // 2, g.y() - 4)  # the top centre of the screen
        self.adjustSize()
        self.move(self._anchor[0] - self.width() // 2, self._anchor[1])

    def set_mic(self, on: bool) -> None:
        self._mic_on = on
        self.fab.set_on(on)
        # Talking: FreeFall floats as its mark with a small label; the text pill steps aside.
        self._set_typing(not on or bool(self.input.text()))
        if self.state in ("idle", "listening"):
            self.set_state("listening" if on else "idle")

    def _set_typing(self, typing: bool) -> None:
        self._typing = typing
        self.capsule.setVisible(typing)
        working = self.state in ("thinking", "acting", "paused", "confirming")
        self._show_stop(typing and working)
        self._presence(self.state, self._steps[-1] if (self.state == "acting" and self._steps) else "")
        self.adjustSize()

    def _presence_stop(self):
        if self.state in ("thinking", "acting", "paused", "confirming"):
            self.stop_clicked.emit()
        else:
            self.mic_toggled.emit(False)  # end the voice session; the pill comes back

    def _presence(self, state: str, text: str = "") -> None:
        voice = not self._typing
        if state in ("idle", "done") and not voice:
            self.presence.hide()
            return
        if state in ("idle", "done"):
            state = "listening" if self._mic_on else "idle"
        label = text or tr("title." + state) if state != "idle" else tr("title.listening")
        self.presence.set(STATE_BLOOM.get(state, "idle"), ORB_ICON.get(state, "mic"), label,
                          stop=voice or state in ("thinking", "acting", "paused", "confirming"))
        self.presence.show()
        self.layout().activate()
        self.adjustSize()  # the window follows the label, so everything stays centred

    def show_no_key(self) -> None:
        """FreeFall's own agent has no API key: say so plainly, and what to do instead."""
        self._set_typing(True)
        self.card.setFixedWidth(CARD_W)
        self._show_card([
            self._fit(Headline("", tr("nokey.title"), 20), CARD_W - 40),
            self._fit(Label(tr("nokey.body"), 15, role="secondary", wrap=True), CARD_W - 40),
            self._actions((tr("nokey.settings"), self.settings_clicked.emit), (tr("error.close"), self._dismiss)),
        ])
        self._fit_pill()
        self.adjustSize()

    def set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        working = state in ("thinking", "acting", "paused", "confirming")
        self.stop.setEnabled(working)
        self._show_stop(working and self._typing)
        current_step = self._steps[-1] if (state == "acting" and self._steps) else ""
        self._presence(state, current_step)
        if state in ("idle", "listening") and not detail:
            self.input.setPlaceholderText(tr("pill.placeholder"))
        elif detail:
            self.input.setPlaceholderText(detail)
        self._restyle_input()
        if state == "thinking" and not self._steps:
            self._task_started = time.monotonic()
        if state == "paused":
            self.card.setFixedWidth(CARD_W)
            self._show_card([
                self._fit(Headline(tr("paused.lead"), tr("paused.bold"), 20), CARD_W - 40),
                self._actions((tr("paused.resume"), self.resume_clicked.emit), (tr("paused.new"), self.focus_input)),
            ])
        elif state == "error":
            self.card.setFixedWidth(CARD_W)
            msg = detail or ""
            items = [self._fit(Headline(tr("error.lead"), "", 20), CARD_W - 40)]
            if msg:
                items.append(self._fit(Label(msg, 15, role="secondary", wrap=True), CARD_W - 40))
            items.append(self._actions((tr("error.retry"), self.retry_clicked.emit), (tr("error.close"), self._dismiss)))
            self._show_card(items)
        elif state in ("idle", "listening") and self.card.isVisible() and not self._listening_text and not self._reply:
            self._hide_card()
        elif state in ("thinking", "acting"):
            self._hide_card()  # while it works the presence label tells what it is doing
        self._fit_pill()
        self.adjustSize()

    def show_user(self, text: str) -> None:
        self._request = text
        self._steps = []
        self._reply = ""
        self._listening_text = ""
        self._task_started = time.monotonic()

    def show_listening(self, text: str = "") -> None:
        """What the user is saying, live, in a speech bubble under the pill."""
        self._listening_text = text
        self._reply = ""
        self._presence("listening")
        if not text:
            self._hide_card()
            return
        self._show_card([self._bubble_text(text, 20)])

    def _bubble_text(self, text: str, size: int = 18, role: str = "primary"):
        from PySide6.QtGui import QFontMetrics

        label = Label(text, size, QFont.Normal, role, wrap=True)
        natural = QFontMetrics(label.font()).horizontalAdvance(text) + 8
        width = max(160, min(CARD_W - 40, natural))
        self.card.setFixedWidth(width + 40)
        label.setFixedWidth(width)
        label.setMinimumHeight(label.heightForWidth(width))
        return label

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
        if self.state == "acting":
            self._presence("acting", description)

    def append_reply(self, delta: str) -> None:
        self._reply += delta

    def show_reply(self, text: str) -> None:
        """The agent's answer, as on-screen text: a speech bubble under the pill.
        No summary and no buttons; the pill stays ready for what comes next."""
        self._reply = text
        self._listening_text = ""
        if not text:
            self._hide_card()
            return
        self._show_card([self._bubble_text(text, 18)])

    def show_confirm(self, summary: str) -> None:
        self.card.setFixedWidth(CARD_W)
        self._presence("confirming")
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
        if not self._typing:
            self._set_typing(True)  # the shortcut brings the text pill back
        self.raise_()
        self.activateWindow()
        self.input.setFocus(Qt.OtherFocusReason)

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
