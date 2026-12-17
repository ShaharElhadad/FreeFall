"""First-run onboarding: five steps (Figma: 06 · Onboarding & Settings)."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QLayout,
    QHBoxLayout,
    QApplication,
    QInputDialog,
    QLabel,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import mcp_setup
from ..config import Settings, get_api_key, set_api_key
from .strings import direction, tr
from .theme import css, current, font, manager
from .widgets import (
    Chip,
    Headline,
    IconLabel,
    Label,
    LineField,
    PillButton,
    ProgressDashes,
    Segmented,
    Select,
    Surface,
    Toggle,
    VoiceBars,
    group,
    hotkey_view,
    row,
    themed,
    paint_shadows,
    soft_shadow,
)

STEPS = 5


def _opaque(c: QColor) -> QColor:
    c = QColor(c)
    c.setAlpha(255)
    return c


class AppIcon(QWidget):
    """The FreeFall app icon."""

    def __init__(self, size: int = 72, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        from .icon import ICON

        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        from PySide6.QtGui import QPixmap

        p.drawPixmap(self.rect(), QPixmap(str(ICON)))


class ThemeCard(QFrame):
    """Selectable preview card: light / dark / match Windows."""

    clicked = Signal(str)

    def __init__(self, key: str, selected: bool, parent=None):
        super().__init__(parent)
        self.key, self.selected = key, selected
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(128)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 92, 8, 8)
        self.label = Label(tr("theme." + key), 14, QFont.DemiBold if selected else QFont.Normal)
        self.label.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.label)
        manager().changed.connect(lambda _t: self.update())

    def set_selected(self, on: bool):
        self.selected = on
        self.label.setFont(font(14, QFont.DemiBold if on else QFont.Normal))
        self.update()

    def mousePressEvent(self, _):
        self.clicked.emit(self.key)

    def paintEvent(self, _):
        t = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        from PySide6.QtGui import QPen

        p.setPen(QPen(t.brand if self.selected else t.hairline, 2 if self.selected else 1))
        p.setBrush(t.bg_row)
        p.drawRoundedRect(r, 16, 16)
        prev = QRectF(r.left() + 8, r.top() + 8, r.width() - 16, 76)
        light = ("#DCE7F7", "#FFFFFF")
        dark = ("#1B2130", "#2A3142")
        p.save()
        clip = QRectF(prev)
        from PySide6.QtGui import QPainterPath

        cp = QPainterPath()
        cp.addRoundedRect(clip, 10, 10)
        p.setClipPath(cp)
        p.setPen(Qt.NoPen)
        if self.key == "system":
            p.fillRect(QRectF(prev.left(), prev.top(), prev.width() / 2, prev.height()), QColor(light[0]))
            p.fillRect(QRectF(prev.center().x(), prev.top(), prev.width() / 2, prev.height()), QColor(dark[0]))
        else:
            p.fillRect(prev, QColor((dark if self.key == "dark" else light)[0]))
        cap = QRectF(prev.left() + 14, prev.top() + 14, prev.width() - 28, 18)
        p.setBrush(QColor((dark if self.key == "dark" else light)[1]))
        p.drawRoundedRect(cap, 9, 9)
        if self.key == "system":
            p.setBrush(QColor(dark[1]))
            p.drawRoundedRect(QRectF(prev.center().x(), cap.top(), cap.right() - prev.center().x(), 18), 9, 9)
        p.setBrush(QColor("#5A6274"))
        rtl = direction() == Qt.RightToLeft
        p.drawEllipse(QRectF(cap.right() - 16 if rtl else cap.left() + 4, cap.top() + 3, 12, 12))
        p.setBrush(QColor("#FFFFFF") if self.key != "dark" else QColor(dark[1]))
        p.drawRoundedRect(QRectF(cap.left(), prev.top() + 40, cap.width(), 26), 6, 6)
        p.restore()


class Onboarding(QWidget):
    """Frameless, rounded window. Emits `finished(settings)` after the last step."""

    finished = Signal(object)
    language_changed = Signal(str)  # the app restarts in the new language
    _agent_status_ready = Signal(object)  # the agents installed here, from a worker thread

    def __init__(self, settings: Settings, mic_level_source: Optional[Callable[[Callable[[float], None]], None]] = None):
        super().__init__(None)
        self.s = settings
        self.setWindowTitle("FreeFall")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setLayoutDirection(direction())
        self._drag_pos = None
        outer = QVBoxLayout(self)
        outer.setSizeConstraint(QLayout.SetFixedSize)
        outer.setContentsMargins(30, 20, 30, 40)
        self.panel = Surface("card", 28)
        self.panel.color = lambda: _opaque(current().bg_card)  # nothing behind shows through
        self.panel.setFixedWidth(520)
        soft_shadow(self.panel, 48, 18, 48)
        outer.addWidget(self.panel)
        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(28, 24, 28, 28)
        lay.setSpacing(20)
        top = QHBoxLayout()
        self.step_label = Label("", 12, role="secondary")
        self.progress = ProgressDashes(STEPS)
        top.addWidget(self.step_label)
        top.addStretch(1)
        top.addWidget(self.progress)
        lay.addLayout(top)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.next_btn = PillButton(tr("ob.next"), True, 48)
        self.back_btn = PillButton(tr("ob.back"), False, 48)
        self.back_btn.setMinimumWidth(110)
        self.next_btn.clicked.connect(self._next)
        self.back_btn.clicked.connect(self._back)
        foot.addWidget(self.next_btn, 1)
        foot.addWidget(self.back_btn)
        lay.addLayout(foot)

        self._build_pages()
        self._goto(0)
        if mic_level_source is not None:
            mic_level_source(self._on_level)

    # -------------------------------------------------------------- pages

    def _page(self, title_lead: str = "", title_bold: str = "", size: float = 26) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(18)
        if title_lead or title_bold:
            v.addWidget(Headline(title_lead, title_bold, size))
        return w, v

    def _build_pages(self):
        s = self.s
        # 1 · welcome
        w, v = self._page()
        v.addWidget(AppIcon(72), 0, Qt.AlignLeading)
        v.addWidget(Headline(tr("ob.welcome.lead"), tr("ob.welcome.bold"), 28))
        v.addWidget(Label(tr("ob.welcome.body"), 15, role="secondary", wrap=True))
        v.addWidget(group([
            row(tr("ob.welcome.talk"), hotkey_view(s.hotkey_summon), icon="mic"),
            row(tr("ob.welcome.stop"), hotkey_view("Esc"), icon="stop"),
            row(tr("ob.welcome.approve"), icon="shield"),
        ]))
        from .strings import language_items

        self.ui_lang = Select(language_items(), s.ui_language, 220)
        self.ui_lang.currentIndexChanged.connect(lambda _i: self._ui_language_changed())
        v.addWidget(group([row(tr("ob.lang"), self.ui_lang)]))
        v.addStretch(1)
        self.stack.addWidget(w)

        # 2 · connect FreeFall to an agent: one line to copy, no key needed
        w, v = self._page("", tr("ob.agents.title"))
        v.setSpacing(14)
        v.addWidget(Label(tr("ob.agents.lead"), 14, role="secondary", wrap=True))
        self.connect_lines = mcp_setup.commands()
        self.connect_target = Segmented([("claude", "Claude Code"), ("codex", "Codex"),
                                         ("agent", tr("ob.agents.yours"))], "claude")
        self.connect_target.changed.connect(self._connect_target_changed)
        v.addWidget(self.connect_target, 0, Qt.AlignLeading)
        box = Surface("group", 20)
        bl = QVBoxLayout(box)
        bl.setContentsMargins(14, 12, 14, 14)
        bl.setSpacing(10)
        self.connect_hint = Label("", 12, role="secondary", wrap=True)
        bl.addWidget(self.connect_hint)
        self.connect_line = QLabel()
        self.connect_line.setWordWrap(True)
        self.connect_line.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.connect_line.setLayoutDirection(Qt.LeftToRight)
        self.connect_line.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.connect_line.setFont(QFont("Consolas", 10))

        def style_line():
            t = current()
            self.connect_line.setStyleSheet(
                f"QLabel {{ color:{css(t.text_primary)}; background:{css(t.bg_row)};"
                f" border:1px solid {css(t.hairline)}; border-radius:12px; padding:10px 12px; }}")

        themed(self.connect_line, style_line)
        bl.addWidget(self.connect_line)
        self.copy_btn = PillButton(tr("ob.agents.copy"), True, 40)
        self.copy_btn.setFont(font(14, QFont.DemiBold))
        self.copy_btn.clicked.connect(lambda: self._copy(self.copy_btn, self.connect_line.text()))
        bl.addWidget(self.copy_btn)
        # connected yet? (from the agents' settings and from FreeFall's list of agents that connected)
        state = QHBoxLayout()
        state.setSpacing(8)
        self.connect_state = Chip(tr("agents.waiting"), "control")
        self.connect_names = Label("", 12, role="secondary")
        state.addWidget(self.connect_state)
        state.addWidget(self.connect_names, 1)
        bl.addLayout(state)
        self._agent_status: list = []
        self._agent_status_ready.connect(self._got_agent_status)
        self._state_timer = QTimer(self)
        self._state_timer.timeout.connect(self._refresh_connect_state)
        v.addWidget(box)
        self._connect_target_changed("claude")

        # FreeFall's own agent (talk to it with the hotkey): optional, with the user's key
        self.builtin_toggle = Toggle(bool(get_api_key(s.provider)))
        v.addWidget(group([row(tr("ob.agents.builtin"), self.builtin_toggle, tr("ob.agents.builtin_desc"))]))
        self.builtin_box = QWidget()
        bl = QVBoxLayout(self.builtin_box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        self.provider = Segmented([("anthropic", "Claude"), ("openai", "OpenAI")], s.provider)
        self.provider.changed.connect(self._provider_changed)
        self.provider_sub = Label("", 12, role="secondary")
        prov = QHBoxLayout()
        prov.addWidget(self.provider)
        prov.addWidget(self.provider_sub, 1)
        bl.addLayout(prov)
        key_row = QHBoxLayout()
        self.key_field = LineField("sk-ant-…", password=True)
        self.key_field.setLayoutDirection(Qt.LeftToRight)
        key_row.addWidget(self.key_field, 1)
        self.key_saved = Chip(tr("ob.ai.key_saved"), "success")
        key_row.addWidget(self.key_saved)
        bl.addLayout(key_row)
        bl.addWidget(Label(tr("ob.ai.key_help"), 11, role="secondary", wrap=True))
        v.addWidget(self.builtin_box)
        self.builtin_box.setVisible(self.builtin_toggle.isChecked())
        self.builtin_toggle.toggled.connect(self._builtin_toggled)
        v.addStretch(1)
        self._provider_changed(s.provider)
        self.stack.addWidget(w)

        # 3 · microphone
        w, v = self._page("", tr("ob.mic.title"))
        mic = Surface("group", 20)
        ml = QVBoxLayout(mic)
        ml.setContentsMargins(18, 18, 18, 18)
        ml.setSpacing(12)
        self.bars = VoiceBars()
        ml.addWidget(self.bars, 0, Qt.AlignHCenter)
        ml.addWidget(Label(tr("ob.mic.say"), 13, role="secondary"), 0, Qt.AlignHCenter)
        self.heard = Chip(tr("ob.mic.silent"), "control")
        ml.addWidget(self.heard, 0, Qt.AlignHCenter)
        v.addWidget(mic)
        from .strings import language_items

        self.voice_lang = Select([("", tr("lang.auto"))] + language_items(auto_label=False), s.language, 220)
        self.listen_toggle = Toggle(s.listen_while_working)
        v.addWidget(group([
            row(tr("ob.mic.lang"), self.voice_lang),
            row(tr("ob.mic.listen"), self.listen_toggle, tr("ob.mic.listen_desc")),
        ]))
        v.addWidget(Label(tr("ob.voice.el_key"), 14, QFont.Medium))
        el_row = QHBoxLayout()
        self.el_field = LineField("ElevenLabs API key", password=True)
        self.el_field.setLayoutDirection(Qt.LeftToRight)
        el_row.addWidget(self.el_field, 1)
        self.el_saved = Chip(tr("ob.ai.key_saved"), "success")
        self.el_saved.setVisible(bool(get_api_key("elevenlabs")))
        el_row.addWidget(self.el_saved)
        v.addLayout(el_row)
        v.addWidget(Label(tr("ob.voice.el_key_desc"), 12, role="secondary", wrap=True))
        v.addStretch(1)
        self.stack.addWidget(w)

        # 4 · look & control
        w, v = self._page("", tr("ob.look.title"))
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.theme_cards = {}
        for key in ("light", "dark", "system"):
            c = ThemeCard(key, key == s.theme)
            c.clicked.connect(self._pick_theme)
            self.theme_cards[key] = c
            cards.addWidget(c, 1)
        v.addLayout(cards)
        self.speed = Segmented([("default", tr("speed.default")), ("fast", tr("speed.fast")), ("fastest", tr("speed.fastest"))], s.speed)
        v.addWidget(group([
            row(tr("ob.look.hotkey"), hotkey_view(s.hotkey_summon), tr("ob.look.hotkey_desc")),
            row(tr("ob.look.speed"), self.speed, tr("ob.look.speed_desc")),
        ]))
        v.addStretch(1)
        self.stack.addWidget(w)

        # 5 · safety
        w, v = self._page("", tr("ob.safe.title"))
        self.confirm_toggle = Toggle(s.confirm_sensitive_actions)
        self.pause_toggle = Toggle(s.pause_on_user_input)
        self.log_toggle = Toggle(s.keep_action_log)
        v.addWidget(group([
            row(tr("ob.safe.confirm"), self.confirm_toggle, tr("ob.safe.confirm_desc")),
            row(tr("ob.safe.pause"), self.pause_toggle, tr("ob.safe.pause_desc")),
            row(tr("ob.safe.log"), self.log_toggle, tr("ob.safe.log_desc")),
        ]))
        v.addWidget(Label(tr("ob.safe.blocked"), 14, QFont.Medium))
        self.chips_row = QHBoxLayout()
        self.chips_row.setSpacing(6)
        v.addLayout(self.chips_row)
        self.blocked = list(s.blocked_apps)
        self._render_chips()
        v.addWidget(Label(tr("ob.safe.esc"), 13, role="secondary"))
        v.addStretch(1)
        self.stack.addWidget(w)

    def _render_chips(self):
        while self.chips_row.count():
            it = self.chips_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        nice = {"1password.exe": "1Password", "bitwarden.exe": "Bitwarden", "keepass.exe": "KeePass",
                "keepassxc.exe": "KeePassXC", "lastpass.exe": "LastPass", "dashlane.exe": "Dashlane"}
        shown = self.blocked[:4]
        for app in shown:
            self.chips_row.addWidget(Chip(nice.get(app, app.replace(".exe", "")), "control"))
        if len(self.blocked) > len(shown):
            self.chips_row.addWidget(Chip(f"+{len(self.blocked) - len(shown)}", "control"))
        add = PillButton(tr("ob.safe.add"), False, 28)
        add.setFont(font(12, QFont.Medium))
        add.clicked.connect(self._add_blocked)
        self.chips_row.addWidget(add)
        self.chips_row.addStretch(1)

    def _add_blocked(self):
        name, ok = QInputDialog.getText(self, "FreeFall", tr("ob.safe.add_prompt"))
        if ok and name.strip():
            n = name.strip().lower()
            if not n.endswith(".exe"):
                n += ".exe"
            if n not in self.blocked:
                self.blocked.append(n)
                self._render_chips()

    # ------------------------------------------------------------ actions

    def _watch_connections(self, on: bool) -> None:
        if on:
            import threading

            from .. import mcp_setup

            def work():
                try:
                    self._agent_status_ready.emit(mcp_setup.status())
                except Exception:
                    self._agent_status_ready.emit([])

            threading.Thread(target=work, daemon=True).start()
            self._state_timer.start(2000)
            self._refresh_connect_state()
        else:
            self._state_timer.stop()

    def _got_agent_status(self, results) -> None:
        self._agent_status = list(results)
        self._refresh_connect_state()

    def _refresh_connect_state(self) -> None:
        from ..connections import is_known, load

        try:
            seen = load()
        except Exception:
            seen = []
        key = self.connect_target.value
        names: list[str] = []
        if key == "agent":
            names = [e["name"] for e in seen if not is_known(e.get("name", ""))]
            connected = bool(names)
        else:
            agent = {"claude": "Claude Code", "codex": "Codex"}[key]
            connected = any(r.client == agent and r.status in ("already", "added") for r in self._agent_status) \
                or any(e.get("name") == agent for e in seen)
        try:
            self.connect_state.setText(tr("agents.connected") if connected else tr("agents.waiting"))
            self.connect_state.role = "success" if connected else "control"
            self.connect_state.restyle()
            self.connect_names.setText(", ".join(names[:3]))
        except RuntimeError:
            pass

    def _connect_target_changed(self, key: str):
        self.connect_line.setText(self.connect_lines[key])
        self.connect_hint.setText(tr("ob.agents.hint_" + key))
        if hasattr(self, "_state_timer"):
            self._refresh_connect_state()
        # a wrapped label only knows its height once it has its width
        w = self.connect_line.width() or 400
        self.connect_line.setMinimumHeight(self.connect_line.heightForWidth(w))
        self.adjustSize()
        self.update()

    def _copy(self, button: PillButton, text: str):
        QApplication.clipboard().setText(text)
        label = button.text()
        button.setText(tr("ob.agents.copied"))
        QTimer.singleShot(1800, lambda: button.setText(label) if button.text() == tr("ob.agents.copied") else None)

    def _builtin_toggled(self, on: bool):
        self.builtin_box.setVisible(on)
        self.adjustSize()
        self.update()

    def _provider_changed(self, key: str):
        self.key_field.setPlaceholderText("sk-ant-…" if key == "anthropic" else "sk-…")
        model = self.s.anthropic_model if key == "anthropic" else self.s.openai_model
        self.provider_sub.setText(tr("ob.ai.claude_sub", model=model) if key == "anthropic" else model)
        self.key_saved.setVisible(bool(get_api_key(key)))

    def _ui_language_changed(self):
        code = self.ui_lang.value()
        if code == self.s.ui_language:
            return
        self.s.ui_language = code
        self.s.save()
        self.language_changed.emit(code)

    def _pick_theme(self, key: str):
        for k, c in self.theme_cards.items():
            c.set_selected(k == key)
        self.s.theme = key
        manager().set_setting(key)

    def _on_level(self, level: float):
        try:
            self.bars.set_level(level)
            if level > 0.08 and self.heard.text() != tr("ob.mic.heard"):
                self.heard.setText(tr("ob.mic.heard"))
                self.heard.role = "success"
                self.heard.restyle()
        except RuntimeError:
            pass

    def _goto(self, i: int):
        self.index = i
        self.stack.setCurrentIndex(i)
        self.progress.set_step(i + 1)
        self.step_label.setText(tr("ob.step", n=i + 1, t=STEPS))
        self.back_btn.setVisible(i > 0)
        self._watch_connections(i == 1)
        self.next_btn.setText(tr("ob.start") if i == 0 else tr("ob.finish") if i == STEPS - 1 else tr("ob.next"))
        self.adjustSize()
        self.update()  # repaint the whole translucent window, not just the changed widgets

    def _next(self):
        if self.index == 1 and self.builtin_toggle.isChecked():
            key = self.key_field.text().strip()
            if key:
                try:
                    set_api_key(self.provider.value, key)
                except Exception:
                    pass
        if self.index == 2:
            key = self.el_field.text().strip()
            if key:
                try:
                    set_api_key("elevenlabs", key)
                    self.el_field.clear()
                    self.el_saved.setVisible(True)
                except Exception:
                    pass
        if self.index < STEPS - 1:
            self._goto(self.index + 1)
        else:
            self._finish()

    def _back(self):
        if self.index > 0:
            self._goto(self.index - 1)

    def _finish(self):
        s = self.s
        s.provider = self.provider.value
        s.language = self.voice_lang.value() or ""
        s.listen_while_working = self.listen_toggle.isChecked()
        s.speed = self.speed.value
        s.confirm_sensitive_actions = self.confirm_toggle.isChecked()
        s.pause_on_user_input = self.pause_toggle.isChecked()
        s.keep_action_log = self.log_toggle.isChecked()
        s.blocked_apps = self.blocked
        s.onboarded = True
        s.save()
        self.finished.emit(s)
        self.close()

    def paintEvent(self, _):
        p = QPainter(self)
        paint_shadows(self, p)

    # dragging the frameless window
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e):
        self._drag_pos = None
