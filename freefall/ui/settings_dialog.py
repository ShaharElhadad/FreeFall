"""Settings window (Figma: 06 · Onboarding & Settings). Changes apply immediately."""

from __future__ import annotations

import os
import sys
import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import Settings, app_dir, get_api_key, set_api_key
from .strings import direction, tr
from .theme import css, current, font, manager
from .widgets import (
    Chip,
    IconLabel,
    Label,
    LineField,
    PillButton,
    Segmented,
    Select,
    Surface,
    Toggle,
    group,
    hotkey_view,
    row,
    themed,
)


class NavItem(QAbstractButton):
    def __init__(self, label: str, icon: str, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(40)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(10)
        self.icon = IconLabel(icon, "primary", 18)
        self.label = Label(label, 14)
        lay.addWidget(self.icon)
        lay.addWidget(self.label, 1)
        self.toggled.connect(self._restyle)
        manager().changed.connect(lambda _t: self._restyle(self.isChecked()))

    def _restyle(self, on: bool):
        self.icon.set_icon(self.icon.name, "brand" if on else "primary")
        self.label.role = "brand" if on else "primary"
        self.label.setFont(font(14, QFont.DemiBold if on else QFont.Normal))
        self.label.restyle()
        self.update()

    def paintEvent(self, _):
        if not self.isChecked():
            return
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(current().bg_row)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)


class SettingsWindow(QWidget):
    """Emits `changed(settings, key)` after every edit; the caller applies it."""

    changed = Signal(object, str)
    voices_loaded = Signal(list)
    agents_loaded = Signal(object)  # the agents installed here, from a worker thread
    check_updates_clicked = Signal()

    def __init__(self, settings: Settings, monitors: list[str], parent=None):
        super().__init__(parent)
        self.s = settings
        self.setWindowTitle(tr("st.title"))
        self.setLayoutDirection(direction())
        self.resize(1000, 760)
        self.setMinimumSize(860, 560)
        themed(self, self._restyle)

        body = QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # sidebar (first = leading side: right in RTL)
        side = Surface("group", 0)
        side.setFixedWidth(230)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 16, 10, 16)
        sl.setSpacing(2)
        body.addWidget(side)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(32, 20, 32, 32)
        cl.setSpacing(24)
        self.scroll.setWidget(content)
        body.addWidget(self.scroll, 1)

        head = QVBoxLayout()
        head.setSpacing(4)
        head.addWidget(Label(tr("st.general"), 26, QFont.DemiBold))
        head.addWidget(Label(tr("st.saved_auto"), 13, role="secondary"))
        cl.addLayout(head)

        s = settings
        self.sections: dict[str, QWidget] = {}

        def section(key: str, title: str, rows: list[QWidget]):
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(8)
            bl.addWidget(Label(title, 13, QFont.DemiBold, "secondary"))
            bl.addWidget(group(rows))
            cl.addWidget(box)
            self.sections[key] = box

        # appearance
        self.theme = Segmented([("light", tr("theme.light")), ("dark", tr("theme.dark")), ("system", tr("theme.system"))], s.theme)
        self.theme.changed.connect(lambda v: self._set("theme", v))
        from .strings import language_items

        self.ui_lang = Select(language_items(), s.ui_language, 220)
        self.ui_lang.currentIndexChanged.connect(lambda _i: self._set("ui_language", self.ui_lang.value()))
        section("general", tr("st.look"), [row(tr("st.theme"), self.theme), row(tr("st.ui_lang"), self.ui_lang)])

        # agents connected to FreeFall (installed ones and ones the user built)
        self.agents_box = Surface("group", 20)
        self.agents_rows = QVBoxLayout(self.agents_box)
        self.agents_rows.setContentsMargins(6, 6, 6, 6)
        self.agents_rows.setSpacing(4)
        abox = QWidget()
        al = QVBoxLayout(abox)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        al.addWidget(Label(tr("st.agents"), 13, QFont.DemiBold, "secondary"))
        al.addWidget(Label(tr("st.agents_desc"), 12, role="secondary", wrap=True))
        al.addWidget(self.agents_box)
        abtns = QHBoxLayout()
        abtns.setSpacing(8)
        self.agents_connect = PillButton(tr("agents.connect_all"), True, 38)
        self.agents_connect.clicked.connect(self._connect_agents)
        self.agents_copy = PillButton(tr("agents.copy_line"), False, 38)
        self.agents_copy.clicked.connect(self._copy_agent_line)
        abtns.addWidget(self.agents_connect)
        abtns.addWidget(self.agents_copy)
        abtns.addStretch(1)
        al.addLayout(abtns)
        cl.addWidget(abox)
        self.sections["agents"] = abox
        self._agent_status: list = []
        self._agents_shown = None
        self.agents_loaded.connect(self._agents_status_ready)
        self._agents_timer = QTimer(self)
        self._agents_timer.timeout.connect(self._show_agents)
        self._agents_timer.start(3000)  # an agent that connects shows up within seconds
        self._load_agent_status()

        # AI
        self.provider = Select([("claude_code", tr("st.provider_cc")), ("anthropic", "Claude API"),
                                ("openai", "OpenAI API")], s.provider, 240)
        self.provider.currentIndexChanged.connect(lambda _i: self._provider_changed())
        self.model = LineField("")
        self.model.setText(self._model_for(s.provider))
        self.model.setFixedWidth(240)
        self.model.setLayoutDirection(Qt.LeftToRight)
        self.model.editingFinished.connect(self._model_changed)
        key_box = QWidget()
        kl = QHBoxLayout(key_box)
        kl.setContentsMargins(0, 0, 0, 0)
        kl.setSpacing(8)
        self.key = LineField("••••••••••••", password=True)
        self.key.setFixedWidth(200)
        self.key.setLayoutDirection(Qt.LeftToRight)
        self.key.editingFinished.connect(self._key_changed)
        self.key_chip = Chip(tr("ob.ai.key_saved"), "success")
        kl.addWidget(self.key_chip)
        kl.addWidget(self.key)
        self.speed = Segmented([("default", tr("speed.default")), ("fast", tr("speed.fast")), ("fastest", tr("speed.fastest"))], s.speed)
        self.speed.changed.connect(lambda v: self._set("speed", v))
        section("ai", tr("st.ai"), [
            row(tr("st.provider"), self.provider),
            row(tr("st.model"), self.model),
            row(tr("st.key"), key_box, tr("st.key_desc")),
            row(tr("st.speed"), self.speed, tr("st.speed_desc")),
        ])
        self._refresh_key_chip()
        self._key_rows_enabled()

        # voice
        self.recognizer = Select([("auto", tr("rec.auto")), ("local", tr("rec.local")), ("elevenlabs", tr("rec.elevenlabs")),
                                  ("openai", tr("rec.openai")), ("off", tr("rec.off"))], s.transcriber, 220)
        self.recognizer.currentIndexChanged.connect(lambda _i: self._set("transcriber", self.recognizer.value()))
        self.voice_lang = Select([("", tr("lang.auto"))] + language_items(auto_label=False), s.language, 220)
        self.voice_lang.currentIndexChanged.connect(lambda _i: self._set("language", self.voice_lang.value() or ""))
        self.listen = Toggle(s.listen_while_working)
        self.listen.toggled.connect(lambda v: self._set("listen_while_working", v))
        self.speak = Toggle(s.speak_replies)
        self.speak.toggled.connect(lambda v: self._set("speak_replies", v))
        el_box = QWidget()
        el = QHBoxLayout(el_box)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(8)
        self.el_key = LineField("••••••••••••", password=True)
        self.el_key.setFixedWidth(200)
        self.el_key.setLayoutDirection(Qt.LeftToRight)
        self.el_key.editingFinished.connect(self._el_key_changed)
        self.el_chip = Chip(tr("ob.ai.key_saved"), "success")
        el.addWidget(self.el_chip)
        el.addWidget(self.el_key)
        self.tts_engine = Select([("auto", tr("tts.auto")), ("elevenlabs", "ElevenLabs"), ("windows", tr("tts.windows"))],
                                 s.tts_engine, 220)
        self.tts_engine.currentIndexChanged.connect(lambda _i: self._set("tts_engine", self.tts_engine.value()))
        self.el_voice = Select([(s.elevenlabs_voice_id, tr("tts.voice_default") if not s.elevenlabs_voice_id
                                 else s.elevenlabs_voice_id)], s.elevenlabs_voice_id, 220)
        self.el_voice.currentIndexChanged.connect(lambda _i: self._set("elevenlabs_voice_id", self.el_voice.value() or ""))
        self.voices_loaded.connect(self._fill_voices)
        section("voice", tr("st.voice"), [
            row(tr("st.recognizer"), self.recognizer),
            row(tr("ob.mic.lang"), self.voice_lang),
            row(tr("ob.mic.listen"), self.listen, tr("ob.mic.listen_desc")),
            row(tr("st.speak"), self.speak),
            row(tr("st.el_key"), el_box, tr("st.el_key_desc")),
            row(tr("st.tts_engine"), self.tts_engine),
            row(tr("st.tts_voice"), self.el_voice, tr("st.tts_voice_desc")),
        ])
        self._refresh_el_chip()
        self._load_voices()

        # control & safety
        self.mouse_speed = Segmented([("deliberate", tr("mouse.deliberate")), ("balanced", tr("mouse.balanced")),
                                      ("fast", tr("mouse.fast"))], s.mouse_speed)
        self.mouse_speed.changed.connect(lambda v: self._set("mouse_speed", v))
        self.typing = Segmented([("type", tr("typing.type")), ("paste", tr("typing.paste"))], s.typing_style)
        self.typing.changed.connect(lambda v: self._set("typing_style", v))
        self.bg_pointer = Toggle(s.background_pointer)
        self.bg_pointer.toggled.connect(lambda v: self._set("background_pointer", v))
        self.return_cursor = Toggle(s.return_cursor)
        self.return_cursor.toggled.connect(lambda v: self._set("return_cursor", v))
        self.pause = Toggle(s.pause_on_user_input)
        self.pause.toggled.connect(lambda v: self._set("pause_on_user_input", v))
        self.confirm = Toggle(s.confirm_sensitive_actions)
        self.confirm.toggled.connect(lambda v: self._set("confirm_sensitive_actions", v))
        self.ui_auto = Toggle(s.ui_automation)
        self.ui_auto.toggled.connect(lambda v: self._set("ui_automation", v))
        self.pipeline = Toggle(s.pipeline_actions)
        self.pipeline.toggled.connect(lambda v: self._set("pipeline_actions", v))
        self.max_steps = QSpinBox()
        self.max_steps.setRange(0, 5000)
        self.max_steps.setSingleStep(50)
        self.max_steps.setSpecialValueText(tr("st.no_limit"))  # shown for 0
        self.max_steps.setValue(s.max_steps)
        self.max_steps.setFixedSize(130, 38)
        self.max_steps.valueChanged.connect(lambda v: self._set("max_steps", v))
        self.monitor = Select([(i, m) for i, m in enumerate(monitors, start=1)] or [(1, "1")], s.monitor, 220)
        self.monitor.currentIndexChanged.connect(lambda _i: self._set("monitor", self.monitor.value()))
        section("control", tr("st.control"), [
            row(tr("ob.look.hotkey"), hotkey_view(s.hotkey_summon), tr("ob.look.hotkey_desc")),
            row(tr("ob.safe.pause"), self.pause, tr("ob.safe.pause_desc")),
            row(tr("st.mouse_speed"), self.mouse_speed, tr("st.mouse_speed_desc")),
            row(tr("st.typing"), self.typing, tr("st.typing_desc")),
            row(tr("st.bg_pointer"), self.bg_pointer, tr("st.bg_pointer_desc")),
            row(tr("st.return_cursor"), self.return_cursor, tr("st.return_cursor_desc")),
            row(tr("ob.safe.confirm"), self.confirm, tr("ob.safe.confirm_desc")),
            row("UI Automation", self.ui_auto),
            row("Pipelining", self.pipeline),
            row(tr("st.max_steps"), self.max_steps),
            row(tr("st.screen"), self.monitor),
        ])

        # privacy
        self.log = Toggle(s.keep_action_log)
        self.log.toggled.connect(lambda v: self._set("keep_action_log", v))
        logs_btn = PillButton(tr("st.logs"), False, 38)
        logs_btn.clicked.connect(self._open_logs)
        section("privacy", tr("st.privacy"), [row(tr("ob.safe.log"), self.log, tr("ob.safe.log_desc")), row(tr("st.logs"), logs_btn)])

        # about
        from ..updater import current_label

        upd_btn = PillButton(tr("upd.check"), True, 38)
        upd_btn.setMinimumWidth(160)
        upd_btn.clicked.connect(self.check_updates_clicked)
        gh_box = QWidget()
        gl = QHBoxLayout(gh_box)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(8)
        self.gh_key = LineField("github_pat_…", password=True)
        self.gh_key.setFixedWidth(200)
        self.gh_key.setLayoutDirection(Qt.LeftToRight)
        self.gh_key.editingFinished.connect(self._gh_key_changed)
        self.gh_chip = Chip(tr("ob.ai.key_saved"), "success")
        self.gh_chip.setVisible(bool(get_api_key("github")))
        gl.addWidget(self.gh_chip)
        gl.addWidget(self.gh_key)
        self.auto_upd = Toggle(s.check_updates)
        self.auto_upd.toggled.connect(lambda v: self._set("check_updates", v))
        section("about", tr("st.about"), [
            row("FreeFall", Label(tr("st.version", v=current_label()), 13, role="secondary")),
            row(tr("upd.check"), upd_btn),
            row(tr("upd.auto"), self.auto_upd),
            row(tr("upd.token"), gh_box, tr("upd.token_desc")),
        ])
        cl.addStretch(1)

        # navigation
        self.nav: list[NavItem] = []
        for key, label, icon in (("general", "st.nav.general", "sliders"), ("agents", "st.nav.agents", "bolt"),
                                 ("ai", "st.nav.ai", "spark"),
                                 ("voice", "st.nav.voice", "mic"), ("control", "st.nav.control", "shield"),
                                 ("privacy", "st.nav.privacy", "lock"), ("about", "st.nav.about", "info")):
            item = NavItem(tr(label), icon)
            item.clicked.connect(lambda _=False, k=key, it=item: self._goto(k, it))
            sl.addWidget(item)
            self.nav.append(item)
        sl.addStretch(1)
        self.nav[0].setChecked(True)

    # ------------------------------------------------------------------ logic

    def _restyle(self):
        t = current()
        self.setStyleSheet(
            f"SettingsWindow, QScrollArea, QScrollArea > QWidget > QWidget {{ background:{css(t.bg_card) if not t.dark else '#18181B'}; }}"
            f" QScrollArea {{ background: {'#FFFFFF' if not t.dark else '#18181B'}; }}"
            f" QSpinBox {{ color:{css(t.text_primary)}; background:{css(t.bg_row)}; border:1px solid {css(t.hairline)};"
            f" border-radius:10px; padding:0 8px; }}"
            f" QScrollBar:vertical {{ background:transparent; width:10px; margin:4px 2px; }}"
            f" QScrollBar::handle:vertical {{ background:{css(t.icon_muted)}; border-radius:3px; min-height:40px; }}"
            f" QScrollBar::add-line, QScrollBar::sub-line {{ height:0; width:0; }}"
            f" QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}")
        pal = self.palette()
        from PySide6.QtGui import QPalette

        pal.setColor(QPalette.Window, QColor("#FFFFFF") if not t.dark else QColor("#18181B"))
        self.setPalette(pal)

    def _goto(self, key: str, item: NavItem):
        for n in self.nav:
            n.setChecked(n is item)
        w = self.sections.get(key)
        if w is not None:
            self.scroll.ensureWidgetVisible(w, 0, 0)
            self.scroll.verticalScrollBar().setValue(w.y() - 8)

    # -------------------------------------------------------------- agents

    def _load_agent_status(self) -> None:
        import threading

        from ..mcp_setup import status

        def work():
            try:
                self.agents_loaded.emit(status())
            except Exception:
                self.agents_loaded.emit([])

        threading.Thread(target=work, daemon=True).start()

    def _agents_status_ready(self, results) -> None:
        self._agent_status = list(results)
        self._agents_shown = None
        self._show_agents()

    def _show_agents(self) -> None:
        from ..connections import ago, overview

        try:
            rows = overview(self._agent_status)
        except Exception:
            rows = []
        snap = [(r["name"], r["connected"], r.get("last_used"), r.get("calls")) for r in rows]
        if snap == self._agents_shown:
            return
        self._agents_shown = snap
        try:
            while self.agents_rows.count():
                it = self.agents_rows.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
        except RuntimeError:
            return
        if not rows:
            self.agents_rows.addWidget(row(tr("agents.none")))
        for r in rows:
            if r.get("last_used"):
                unit, n = ago(r["last_used"])
                desc = tr("agents.last_used", when=tr("agents.when_" + unit, n=n))
                if (r.get("calls") or 0) > 1:
                    desc += " · " + tr("agents.calls", n=r["calls"])
            elif r["connected"]:
                desc = tr("agents.never_used")
            else:
                desc = tr("agents.installed")
            if r.get("custom"):
                desc = tr("agents.custom") + " · " + desc
            chip = Chip(tr("agents.connected") if r["connected"] else tr("agents.not_connected"),
                        "success" if r["connected"] else "control")
            self.agents_rows.addWidget(row(r["name"], chip, desc))
        self.agents_connect.setVisible(any(not r["connected"] and r.get("installed") for r in rows))

    def _connect_agents(self) -> None:
        import threading

        from ..mcp_setup import setup, status

        self.agents_connect.setEnabled(False)

        def work():
            try:
                setup()
                self.agents_loaded.emit(status())
            except Exception:
                self.agents_loaded.emit(self._agent_status)

        threading.Thread(target=work, daemon=True).start()
        QTimer.singleShot(4000, lambda: self.agents_connect.setEnabled(True))

    def _copy_agent_line(self) -> None:
        from PySide6.QtWidgets import QApplication

        from ..mcp_setup import commands

        QApplication.clipboard().setText(commands()["agent"])
        self.agents_copy.setText(tr("ob.agents.copied"))
        QTimer.singleShot(1800, lambda: self.agents_copy.setText(tr("agents.copy_line")))

    def _set(self, key: str, value) -> None:
        setattr(self.s, key, value)
        self.s.save()
        if key == "theme":
            manager().set_setting(value)
        self.changed.emit(self.s, key)

    def _provider_changed(self):
        prov = self.provider.value()
        self.s.provider = prov
        self.model.setText(self._model_for(prov))
        self._refresh_key_chip()
        self._key_rows_enabled()
        self.s.save()
        self.changed.emit(self.s, "provider")

    def _model_changed(self):
        text = self.model.text().strip()
        if not text:
            return
        if self.s.provider == "claude_code":
            self.s.claude_code_model = text
        elif self.s.provider == "anthropic":
            self.s.anthropic_model = text
        else:
            self.s.openai_model = text
        self.s.save()
        self.changed.emit(self.s, "model")

    def _model_for(self, provider: str) -> str:
        return {"claude_code": self.s.claude_code_model, "anthropic": self.s.anthropic_model}.get(
            provider, self.s.openai_model)

    def _key_rows_enabled(self) -> None:
        self.key.setEnabled(self.s.provider != "claude_code")  # Claude Code needs no key here

    def _key_changed(self):
        text = self.key.text().strip()
        if not text or self.s.provider == "claude_code":
            return
        try:
            set_api_key(self.s.provider, text)
        except Exception:
            return
        self.key.clear()
        self._refresh_key_chip()
        self.changed.emit(self.s, "api_key")

    def _refresh_key_chip(self):
        self.key_chip.setVisible(bool(get_api_key(self.s.provider)))

    def _gh_key_changed(self):
        text = self.gh_key.text().strip()
        if not text:
            return
        try:
            set_api_key("github", text)
        except Exception:
            return
        self.gh_key.clear()
        self.gh_chip.setVisible(True)

    # -- ElevenLabs --

    def _el_key_changed(self):
        text = self.el_key.text().strip()
        if not text:
            return
        try:
            set_api_key("elevenlabs", text)
        except Exception:
            return
        self.el_key.clear()
        self._refresh_el_chip()
        self.changed.emit(self.s, "elevenlabs_key")
        self._load_voices()

    def _refresh_el_chip(self):
        has = bool(get_api_key("elevenlabs"))
        self.el_chip.setVisible(has)
        self.el_voice.setEnabled(has)

    def _load_voices(self):
        """Fetch the account's voices off the UI thread; fills the voice list."""
        key = get_api_key("elevenlabs")
        if not key:
            return

        def work():
            try:
                from ..elevenlabs import ElevenLabs

                voices = ElevenLabs(key, timeout=15).voices()
            except Exception:
                return
            self.voices_loaded.emit([(v.voice_id, v.name) for v in voices])

        threading.Thread(target=work, name="freefall-voices", daemon=True).start()

    def _fill_voices(self, voices: list):
        current = self.s.elevenlabs_voice_id
        self.el_voice.blockSignals(True)
        self.el_voice.clear()
        self.el_voice.addItem(tr("tts.voice_default"), "")
        for vid, name in voices:
            self.el_voice.addItem(name, vid)
        i = self.el_voice.findData(current)
        self.el_voice.setCurrentIndex(i if i >= 0 else 0)
        self.el_voice.blockSignals(False)

    def _open_logs(self):
        path = app_dir() / "logs"
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
