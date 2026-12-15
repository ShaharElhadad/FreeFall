"""Settings window."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings, get_api_key, set_api_key
from ..speed import SPEEDS


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, monitors: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Freefall settings")
        self.setMinimumWidth(520)
        self.s = settings
        tabs = QTabWidget()

        # --- AI -------------------------------------------------------------
        ai = QWidget()
        f = QFormLayout(ai)
        self.provider = QComboBox()
        self.provider.addItem("Claude (Anthropic)", "anthropic")
        self.provider.addItem("OpenAI", "openai")
        self.provider.setCurrentIndex(max(self.provider.findData(settings.provider), 0))
        self.anthropic_model = QLineEdit(settings.anthropic_model)
        self.openai_model = QLineEdit(settings.openai_model)
        self.anthropic_key = QLineEdit()
        self.anthropic_key.setEchoMode(QLineEdit.Password)
        self.anthropic_key.setPlaceholderText(
            "stored" if get_api_key("anthropic") else "sk-ant-…  (or run `ant auth login`)"
        )
        self.openai_key = QLineEdit()
        self.openai_key.setEchoMode(QLineEdit.Password)
        self.openai_key.setPlaceholderText("stored" if get_api_key("openai") else "sk-…")
        self.speed = QComboBox()
        for k, p in SPEEDS.items():
            self.speed.addItem(p.label, k)
        self.speed.setCurrentIndex(max(self.speed.findData(settings.speed), 0))
        f.addRow("Provider", self.provider)
        f.addRow("Claude model", self.anthropic_model)
        f.addRow("Anthropic API key", self.anthropic_key)
        f.addRow("OpenAI model", self.openai_model)
        f.addRow("OpenAI API key", self.openai_key)
        f.addRow("Default speed", self.speed)
        note = QLabel("Keys are kept in Windows Credential Manager, never in the settings file.")
        note.setWordWrap(True)
        f.addRow(note)
        tabs.addTab(ai, "AI")

        # --- Voice ----------------------------------------------------------
        vo = QWidget()
        f = QFormLayout(vo)
        self.voice_enabled = QCheckBox("Turn the microphone on when Freefall opens")
        self.voice_enabled.setChecked(settings.voice_enabled)
        self.transcriber = QComboBox()
        for label, key in [("Automatic", "auto"), ("OpenAI", "openai"), ("Local Whisper (offline)", "local"), ("Off", "off")]:
            self.transcriber.addItem(label, key)
        self.transcriber.setCurrentIndex(max(self.transcriber.findData(settings.transcriber), 0))
        self.language = QLineEdit(settings.language)
        self.language.setPlaceholderText("auto  (e.g. he, en)")
        self.listen_while_working = QCheckBox("Keep listening while working (speak to interrupt)")
        self.listen_while_working.setChecked(settings.listen_while_working)
        self.speak_replies = QCheckBox("Read replies aloud")
        self.speak_replies.setChecked(settings.speak_replies)
        f.addRow(self.voice_enabled)
        f.addRow("Speech recognition", self.transcriber)
        f.addRow("Language", self.language)
        f.addRow(self.listen_while_working)
        f.addRow(self.speak_replies)
        tabs.addTab(vo, "Voice")

        # --- Control ----------------------------------------------------------
        co = QWidget()
        f = QFormLayout(co)
        self.hotkey = QLineEdit(settings.hotkey_summon)
        self.monitor = QComboBox()
        for i, label in enumerate(monitors, start=1):
            self.monitor.addItem(label, i)
        self.monitor.setCurrentIndex(max(self.monitor.findData(settings.monitor), 0))
        self.pause_on_input = QCheckBox("Pause when I use the mouse or keyboard")
        self.pause_on_input.setChecked(settings.pause_on_user_input)
        self.confirm = QCheckBox("Ask before sending, buying, deleting or changing settings")
        self.confirm.setChecked(settings.confirm_sensitive_actions)
        self.ui_automation = QCheckBox("Read buttons and fields via UI Automation (more precise)")
        self.ui_automation.setChecked(settings.ui_automation)
        self.pipeline = QCheckBox("Start each action while the AI is still planning the next (faster)")
        self.pipeline.setChecked(settings.pipeline_actions)
        self.max_steps = QSpinBox()
        self.max_steps.setRange(10, 2000)
        self.max_steps.setValue(settings.max_steps)
        self.blocked = QPlainTextEdit("\n".join(settings.blocked_apps))
        self.blocked.setFixedHeight(90)
        self.keep_log = QCheckBox("Keep a text log of actions (no screenshots or audio)")
        self.keep_log.setChecked(settings.keep_action_log)
        f.addRow("Summon hotkey", self.hotkey)
        f.addRow("Screen", self.monitor)
        f.addRow(self.pause_on_input)
        f.addRow(self.confirm)
        f.addRow(self.ui_automation)
        f.addRow(self.pipeline)
        f.addRow("Max steps per task", self.max_steps)
        f.addRow("Never operate these apps", self.blocked)
        f.addRow(self.keep_log)
        tabs.addTab(co, "Control & privacy")

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(buttons)

    def apply(self) -> Settings:
        s = self.s
        s.provider = self.provider.currentData()
        s.anthropic_model = self.anthropic_model.text().strip() or s.anthropic_model
        s.openai_model = self.openai_model.text().strip() or s.openai_model
        s.speed = self.speed.currentData()
        s.voice_enabled = self.voice_enabled.isChecked()
        s.transcriber = self.transcriber.currentData()
        s.language = self.language.text().strip()
        s.listen_while_working = self.listen_while_working.isChecked()
        s.speak_replies = self.speak_replies.isChecked()
        s.hotkey_summon = self.hotkey.text().strip() or s.hotkey_summon
        s.monitor = self.monitor.currentData() or 1
        s.pause_on_user_input = self.pause_on_input.isChecked()
        s.confirm_sensitive_actions = self.confirm.isChecked()
        s.max_steps = self.max_steps.value()
        s.ui_automation = self.ui_automation.isChecked()
        s.pipeline_actions = self.pipeline.isChecked()
        s.blocked_apps = [l.strip().lower() for l in self.blocked.toPlainText().splitlines() if l.strip()]
        s.keep_action_log = self.keep_log.isChecked()
        if self.anthropic_key.text().strip():
            set_api_key("anthropic", self.anthropic_key.text().strip())
        if self.openai_key.text().strip():
            set_api_key("openai", self.openai_key.text().strip())
        s.save()
        return s
