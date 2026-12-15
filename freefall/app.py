"""Application controller: wires the session, voice, hooks and UI together."""

from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import winutil
from .actionlog import ActionLog
from .agent.base import Backend, system_prompt
from .config import Settings, app_dir, get_api_key
from .executor import Executor
from .screen import ScreenCapturer
from .session import Session, State
from .tts import Speaker
from .ui.bridge import Bridge
from .ui.glow import ScreenGlow
from .ui.icon import app_icon
from .ui.overlay import Overlay
from .ui.settings_dialog import SettingsDialog
from .voice import VoiceListener, make_transcriber
from .winhooks import Hooks
from .winput import default_driver

WORKING = {State.THINKING.value, State.ACTING.value, State.CONFIRMING.value}


class Controller(QObject):
    def __init__(self, app: QApplication, settings: Settings):
        super().__init__()
        self.app = app
        self.settings = settings
        self.bridge = Bridge()
        self.overlay = Overlay(settings.speed)
        self.glow = ScreenGlow()
        self.glow.stay_below(self.overlay)
        self.capturer = ScreenCapturer(settings.monitor)
        self.log = ActionLog(settings.keep_action_log)
        self.executor = Executor(
            default_driver(),
            self.capturer,
            blocked_apps=settings.blocked_apps,
            on_point=lambda x, y, k: self.bridge.point.emit(x, y, k),
            own_windows=self._own_windows,
        )
        self.session = Session(
            self._make_backend,
            self.executor,
            self.bridge,
            speed_name=lambda: self.settings.speed,
            attach_screenshots=settings.attach_screenshot_after_actions,
            max_steps=settings.max_steps,
            log=self.log,
            pipeline=settings.pipeline_actions,
        )
        self.executor.ui_enabled = settings.ui_automation
        self.voice: Optional[VoiceListener] = None
        self.speaker = Speaker(on_busy=self._on_speaking_reply)
        self.hooks = Hooks(
            settings.hotkey_summon,
            on_hotkey=self.bridge.hotkey.emit,
            on_escape=self.bridge.escape.emit,
            on_user_input=self.bridge.user_input.emit,
        )
        self.hooks.takeover_enabled = settings.pause_on_user_input
        self._return_focus_to = 0
        self._own_hwnds: list[int] = []
        self._connect()
        self._tray()
        self._place_windows()

    # ------------------------------------------------------------- plumbing

    def _make_backend(self) -> Backend:
        s = self.settings
        prompt = system_prompt(
            os_name="Windows",
            confirm=s.confirm_sensitive_actions,
            auto_screenshot=s.attach_screenshot_after_actions,
        )
        if s.provider == "openai":
            from .agent.openai_backend import OpenAIBackend

            return OpenAIBackend(s.openai_model, prompt, get_api_key("openai"),
                                 confirm_tool=s.confirm_sensitive_actions)
        from .agent.anthropic_backend import AnthropicBackend

        return AnthropicBackend(s.anthropic_model, prompt, get_api_key("anthropic"),
                                confirm_tool=s.confirm_sensitive_actions)

    def _own_windows(self) -> list[int]:
        return list(self._own_hwnds)

    def _connect(self) -> None:
        b, o = self.bridge, self.overlay
        b.state_changed.connect(self._on_state)
        b.user_said.connect(o.show_user)
        b.note_added.connect(lambda t: o.show_detail(t.strip()[-160:]) if t.strip() else None)
        b.reply_delta_added.connect(o.append_reply)
        b.reply_ready.connect(self._on_reply)
        b.action_started.connect(o.show_detail)
        b.confirm_requested.connect(self._on_confirm)
        b.error_raised.connect(lambda m: o.set_state("error", m))
        b.point.connect(self.glow.ripple)
        b.mic_level.connect(o.orb.set_level)
        b.mic_speaking.connect(self._on_mic_speaking)
        b.heard.connect(self._on_heard)
        b.voice_error.connect(lambda m: o.show_detail(m))
        b.hotkey.connect(self.toggle)
        b.escape.connect(self.session.stop)
        b.user_input.connect(self._on_user_input)

        o.submitted.connect(self._on_typed)
        o.stop_clicked.connect(self.session.stop)
        o.mic_toggled.connect(self._set_voice)
        o.speed_changed.connect(self._on_speed)
        o.approve_clicked.connect(lambda: self.session.answer_confirmation(True))
        o.deny_clicked.connect(lambda: self.session.answer_confirmation(False))
        o.settings_clicked.connect(self.open_settings)
        o.new_clicked.connect(self._new_conversation)
        o.hide_clicked.connect(self.hide)

    def _tray(self) -> None:
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(f"Freefall — {self.settings.hotkey_summon}")
        menu = QMenu()
        menu.addAction(QAction("Open Freefall", menu, triggered=self.show))
        menu.addAction(QAction("Settings…", menu, triggered=self.open_settings))
        menu.addAction(QAction("Open log folder", menu, triggered=self._open_logs))
        menu.addSeparator()
        menu.addAction(QAction("Quit", menu, triggered=self.quit))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.toggle() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def _target_screen(self):
        rect = self.capturer.monitor_rect()
        screens = QGuiApplication.screens()
        for s in screens:  # match the captured monitor by physical size
            dpr = s.devicePixelRatio() or 1.0
            g = s.geometry()
            if round(g.width() * dpr) == rect.width and round(g.height() * dpr) == rect.height:
                return s, rect
        return QGuiApplication.primaryScreen(), rect

    def _place_windows(self) -> None:
        screen, rect = self._target_screen()
        self.overlay.place(screen)
        self.glow.cover(screen, rect)

    def start(self) -> None:
        self.hooks.start()
        QTimer.singleShot(1500, self._report_hook_error)
        self.show()

    def _report_hook_error(self) -> None:
        if self.hooks.error:
            self.tray.showMessage("Freefall", self.hooks.error, QSystemTrayIcon.Warning)

    # ---------------------------------------------------------- show / hide

    def toggle(self) -> None:
        if self.overlay.isVisible() and not self.session.busy:
            if self.overlay.input.hasFocus():
                self.hide()
                return
        self.show(focus=True)

    def show(self, focus: bool = True) -> None:
        fg = winutil.foreground()
        if fg.hwnd and fg.hwnd not in self._own_hwnds:
            self._return_focus_to = fg.hwnd
        self._place_windows()
        self.overlay.show()
        hwnd = int(self.overlay.winId())
        if hwnd not in self._own_hwnds:
            self._own_hwnds.append(hwnd)
            winutil.exclude_from_capture(hwnd)
        if focus:
            winutil.set_no_activate(hwnd, False)
            self.overlay.focus_input()
        if self.settings.voice_enabled and self.voice is None:
            self._set_voice(True)

    def hide(self) -> None:
        self._set_voice(False)
        self.overlay.hide()

    def quit(self) -> None:
        self.session.stop()
        self._set_voice(False)
        self.hooks.stop()
        self.tray.hide()
        self.app.quit()

    # ---------------------------------------------------------------- input

    def _give_focus_back(self) -> None:
        """The agent must type into the user's app, not into our text field."""
        hwnd = int(self.overlay.winId())
        winutil.set_no_activate(hwnd, True)
        if self._return_focus_to:
            winutil.activate(self._return_focus_to)

    def _on_typed(self, text: str) -> None:
        self._give_focus_back()
        self.session.submit(text)

    def _on_heard(self, text: str) -> None:
        if not self.overlay.isVisible():
            return
        if self.session.busy and not self.settings.listen_while_working:
            return
        self.session.submit(text)

    def _on_user_input(self, kind: str) -> None:
        if self.settings.pause_on_user_input:
            self.session.pause("You took over the " + kind + ". Say “continue” or give a new instruction.")

    def _on_speed(self, key: str) -> None:
        self.settings.speed = key
        self.settings.save()

    # ---------------------------------------------------------------- voice

    def _set_voice(self, on: bool) -> None:
        if on and self.voice is None:
            try:
                tr = make_transcriber(
                    self.settings.transcriber,
                    openai_key=get_api_key("openai"),
                    openai_model=self.settings.transcription_model,
                    local_model=self.settings.local_whisper_model,
                )
            except Exception as e:
                tr = None
                self.overlay.show_detail(f"Voice unavailable: {e}")
            if tr is None:
                self.overlay.set_mic(False)
                self.overlay.show_detail(
                    "Voice needs an OpenAI key or the local Whisper add-on (see README). You can type instead."
                )
                return
            b = self.bridge
            self.voice = VoiceListener(
                tr, on_text=b.heard.emit, on_level=b.mic_level.emit,
                on_speaking=b.mic_speaking.emit, on_error=b.voice_error.emit,
                language=self.settings.language,
            )
            try:
                self.voice.start()
            except Exception as e:
                self.voice = None
                self.overlay.set_mic(False)
                self.overlay.show_detail(f"Microphone unavailable: {e}")
                return
            self.overlay.set_mic(True)
            if not self.session.busy:
                self.overlay.set_state("listening")
        elif not on and self.voice is not None:
            self.voice.stop()
            self.voice = None
            self.overlay.set_mic(False)
            if not self.session.busy:
                self.overlay.set_state("idle")

    def _on_mic_speaking(self, speaking: bool) -> None:
        if speaking and not self.session.busy:
            self.overlay.set_state("listening", "")

    def _on_speaking_reply(self, busy: bool) -> None:
        if self.voice is not None:
            self.voice.mute(busy)  # don't transcribe our own voice

    # ---------------------------------------------------------------- state

    def _on_state(self, state: str, detail: str) -> None:
        if state == "idle" and self.voice is not None and not detail:
            state = "listening"
        self.overlay.set_state(state, detail)
        self.glow.set_state(state)
        if self.overlay.isVisible():
            self.overlay.raise_()  # keep the bar above the full-screen glow layer
        self.hooks.arm(state in WORKING)
        if state in WORKING:
            self.speaker.stop()

    def _on_reply(self, text: str) -> None:
        self.overlay.show_reply(text)
        if self.settings.speak_replies:
            self.speaker.say(text)

    def _on_confirm(self, summary: str) -> None:
        self.overlay.show_confirm(summary)
        self.tray.showMessage("Freefall needs your OK", summary, QSystemTrayIcon.Information, 4000)

    def _new_conversation(self) -> None:
        self.session.new_conversation()
        self.overlay.show_reply("")
        self.overlay.user_line.setText("")
        self.overlay.set_state("listening" if self.voice else "idle")

    # ------------------------------------------------------------- settings

    def open_settings(self) -> None:
        import mss

        with getattr(mss, "MSS", mss.mss)() as sct:
            monitors = [f"Screen {i}: {m['width']}×{m['height']}" for i, m in enumerate(sct.monitors[1:], 1)]
        dlg = SettingsDialog(self.settings, monitors)
        if dlg.exec():
            old_provider = (self.settings.provider, self.settings.anthropic_model, self.settings.openai_model)
            s = dlg.apply()
            self.capturer.monitor_index = s.monitor
            self.executor.blocked = {a.lower() for a in s.blocked_apps}
            self.session.max_steps = s.max_steps
            self.session.pipeline = s.pipeline_actions
            self.executor.ui_enabled = s.ui_automation
            self.log.enabled = s.keep_action_log
            self.hooks.takeover_enabled = s.pause_on_user_input
            self.overlay.speed.setCurrentIndex(max(self.overlay.speed.findData(s.speed), 0))
            # Backend-affecting changes start a fresh conversation.
            self.session.new_conversation()
            self.session.backend = None
            self._place_windows()
            if (s.provider, s.anthropic_model, s.openai_model) != old_provider:
                self.overlay.show_detail(f"Now using {'OpenAI' if s.provider == 'openai' else 'Claude'}.")
            if self.voice is not None:  # pick up voice changes
                self._set_voice(False)
                self._set_voice(True)
            if s.hotkey_summon != self.hooks.hotkey:
                QMessageBox.information(None, "Freefall", "Restart Freefall to use the new hotkey.")

    def _open_logs(self) -> None:
        import os

        path = app_dir() / "logs"
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]


def run() -> int:
    winutil.set_dpi_awareness()
    app = QApplication(sys.argv)
    app.setApplicationName("Freefall")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    settings = Settings.load()
    ctl = Controller(app, settings)
    ctl.start()
    return app.exec()
