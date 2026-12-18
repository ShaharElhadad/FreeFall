"""Application controller: wires the session, voice, hooks and UI together."""

from __future__ import annotations

import sys
import time
from typing import Optional

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QAction, QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import winutil
from .actionlog import ActionLog
from .agent.base import Backend, current_os, system_prompt
from .config import Settings, app_dir, get_api_key
from .executor import Executor
from .screen import ScreenCapturer
from .session import Session, State
from .tts import Speaker
from .ui import strings, theme
from .ui.bridge import Bridge
from .ui.describe import describe
from .ui.glow import ScreenGlow
from .ui.icon import app_icon
from .ui.onboarding import Onboarding
from .ui.overlay import Overlay
from .ui.settings_dialog import SettingsWindow
from .ui.strings import tr
from .voice import VoiceListener, make_transcriber
from .winhooks import Hooks
from .winput import default_driver

WORKING = {State.THINKING.value, State.ACTING.value, State.CONFIRMING.value}
BACKEND_KEYS = {"provider", "model", "api_key", "confirm_sensitive_actions"}
VOICE_KEYS = {"transcriber", "language", "elevenlabs_key", "elevenlabs_stt_model"}
TTS_KEYS = {"tts_engine", "elevenlabs_key", "elevenlabs_voice_id", "elevenlabs_tts_model", "language"}


class Controller(QObject):
    def __init__(self, app: QApplication, settings: Settings):
        super().__init__()
        self.app = app
        self.settings = settings
        self.bridge = Bridge()
        self.overlay = Overlay(settings.speed)
        self.glow = ScreenGlow()
        self.glow.stay_below(self.overlay)
        self.capturer = ScreenCapturer(settings.monitor, exclude=self._capture_hidden)
        # Our windows, left out of the agent's screenshots (only for the moment of each grab).
        self._capture_hwnds: list[int] = [int(self.glow.winId()), int(self.overlay.winId())]
        for h in self._capture_hwnds:
            winutil.register_own_window(h)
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
        self.session.describe = describe
        self.executor.ui_enabled = settings.ui_automation
        self.voice: Optional[VoiceListener] = None
        self._live_text, self._live_at = "", 0.0  # a spoken request already sent while the user speaks
        self._live_seen = 0.0
        self.speaker = Speaker(on_busy=self._on_speaking_reply, on_error=self.log_error)
        self._configure_speaker()
        self.hooks = Hooks(
            settings.hotkey_summon,
            on_hotkey=self.bridge.hotkey.emit,
            on_escape=self.bridge.escape.emit,
            on_user_input=self.bridge.user_input.emit,
        )
        self.hooks.takeover_enabled = settings.pause_on_user_input
        self.executor.block_user_mouse = self.hooks.block_mouse
        self.executor.return_cursor = settings.return_cursor
        self.executor.background_pointer = settings.background_pointer
        self.executor.on_annotate = lambda marks, clear: self.bridge.annotate.emit(marks, clear)
        self._apply_mouse_speed(settings.mouse_speed)
        self.executor.typing_style = settings.typing_style
        self.session.browser_text_first = settings.browser_text_first
        self.session.live_view = settings.live_view
        self._return_focus_to = 0
        self._own_hwnds: list[int] = []
        self._last_request = ""
        self._settings_win: Optional[SettingsWindow] = None
        self._onboarding: Optional[Onboarding] = None
        self._level_listeners: list = []
        self._pending_update = None
        self.brain = None  # Claude Code, when it is FreeFall's brain
        self._connect()
        self._tray()
        self._place_windows()

    # ------------------------------------------------------------- plumbing

    def _make_backend(self) -> Backend:
        s = self.settings
        prompt = system_prompt(
            os_name=current_os(),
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

    def _capture_hidden(self) -> list[int]:
        return list(self._capture_hwnds)

    def _hide_from_agent(self, widget) -> None:
        hwnd = int(widget.winId())
        if hwnd not in self._capture_hwnds:
            self._capture_hwnds.append(hwnd)
            winutil.register_own_window(hwnd)

    def _connect(self) -> None:
        b, o = self.bridge, self.overlay
        b.state_changed.connect(self._on_state)
        b.user_said.connect(self._on_user_said)
        b.note_added.connect(lambda t: o.show_detail(t.strip()[-120:]) if t.strip() else None)
        b.reply_delta_added.connect(o.append_reply)
        b.reply_ready.connect(self._on_reply)
        b.action_started.connect(o.add_step)
        b.confirm_requested.connect(self._on_confirm)
        b.error_raised.connect(lambda m: o.set_state("error", m))
        b.point.connect(self.glow.ripple)
        b.annotate.connect(lambda marks, clear: self.glow.annotate(marks, clear))
        b.mic_level.connect(self._on_level)
        b.mic_speaking.connect(self._on_mic_speaking)
        b.selftest_done.connect(self._show_selftest)
        b.update_result.connect(self._on_update_result)
        b.update_downloaded.connect(self._install_update)
        b.heard.connect(self._on_heard)
        b.heard_partial.connect(self._on_heard_partial)
        b.voice_error.connect(lambda m: o.show_detail(m))
        b.hotkey.connect(self.toggle)
        b.escape.connect(self._stop_all)
        b.cc_step.connect(self._on_cc_step)
        b.user_input.connect(self._on_user_input)

        o.submitted.connect(self._on_typed)
        o.stop_clicked.connect(self._stop_all)
        o.mic_toggled.connect(self._set_voice)
        o.speed_changed.connect(self._on_speed)
        o.approve_clicked.connect(lambda: self.session.answer_confirmation(True))
        o.deny_clicked.connect(lambda: self.session.answer_confirmation(False))
        o.resume_clicked.connect(self.session.resume)
        o.retry_clicked.connect(lambda: self.session.submit(self._last_request) if self._last_request else None)
        o.settings_clicked.connect(self.open_settings)
        o.new_clicked.connect(self._new_conversation)
        o.hide_clicked.connect(self.hide)

    def _tray(self) -> None:
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(f"FreeFall · {self.settings.hotkey_summon}")
        menu = QMenu()
        menu.setLayoutDirection(strings.direction())
        menu.addAction(QAction(tr("tray.open"), menu, triggered=self.show))
        menu.addAction(QAction(tr("tray.settings"), menu, triggered=self.open_settings))
        menu.addAction(QAction(tr("tray.logs"), menu, triggered=self._open_logs))
        menu.addAction(QAction(tr("tray.selftest"), menu, triggered=self.run_selftest))
        menu.addAction(QAction(tr("upd.check"), menu, triggered=lambda: self.check_updates(True)))
        menu.addAction(QAction(tr("agents.connect"), menu, triggered=self.connect_agents))
        menu.addSeparator()
        menu.addAction(QAction(tr("tray.quit"), menu, triggered=self.quit))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.toggle() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def _target_screen(self):
        rect = self.capturer.monitor_rect()
        for s in QGuiApplication.screens():  # match the captured monitor by physical size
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
        if self._use_claude_code():
            QTimer.singleShot(3000, lambda: self._claude().warm_up())  # ready before the first request
        QTimer.singleShot(1500, self._report_hook_error)
        if self.settings.check_updates:
            QTimer.singleShot(20000, lambda: self.check_updates(False))
        if not self.settings.onboarded:
            self.open_onboarding()
        else:
            self.show()

    def _report_hook_error(self) -> None:
        if self.hooks.error:
            self.tray.showMessage("FreeFall", self.hooks.error, QSystemTrayIcon.Warning)

    # ----------------------------------------------------------- onboarding

    def open_onboarding(self) -> None:
        self._onboarding = Onboarding(self.settings, mic_level_source=self._level_listeners.append)
        self._onboarding.language_changed.connect(lambda _code: self.restart())
        self._onboarding.finished.connect(self._onboarding_done)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self._onboarding.adjustSize()
        self._onboarding.move(screen.center() - self._onboarding.rect().center())
        self._onboarding.show()
        self._hide_from_agent(self._onboarding)
        if self.settings.voice_enabled:
            self._set_voice(True)  # drives the mic test

    def _onboarding_done(self, s: Settings) -> None:
        self._level_listeners.clear()
        self._apply_all(s)
        self._onboarding = None
        self.show()

    # ---------------------------------------------------------- show / hide

    def toggle(self) -> None:
        if self.overlay.isVisible() and not self.session.busy and self.overlay.input.hasFocus():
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
        if focus:
            winutil.set_no_activate(hwnd, False)
            self.overlay.focus_input()
        if self.settings.voice_enabled and self.voice is None:
            self._set_voice(True)

    def hide(self) -> None:
        self._set_voice(False)
        self.overlay.hide()

    def quit(self) -> None:
        if self.brain is not None:
            self.brain.close()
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
        # only when the bar has the focus: if the agent moved on to another window, leave it there
        if self._return_focus_to and winutil.foreground().hwnd in self._own_hwnds:
            winutil.activate(self._return_focus_to)

    def _on_user_said(self, text: str) -> None:
        if not self.session.busy or self.overlay.state in ("idle", "listening", "done", "error"):
            self._last_request = text
            self.overlay.show_user(text)

    def _has_agent_key(self) -> bool:
        """Whether FreeFall's own agent can reach its AI provider (a key, or a sign-in)."""
        import os

        if self.settings.provider == "openai":
            return bool(get_api_key("openai") or os.environ.get("OPENAI_API_KEY"))
        if get_api_key("anthropic") or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            return True
        from pathlib import Path

        return any((Path(d) / "anthropic").is_dir() for d in (
            os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config", os.environ.get("APPDATA") or ""))  # ant auth login

    def _use_claude_code(self) -> bool:
        """FreeFall's bar works through Claude Code (the user's subscription) unless the user
        chose FreeFall's own agent and gave it a key."""
        from . import claude_brain

        if self.settings.provider == "claude_code":
            return claude_brain.available()
        return not self._has_agent_key() and claude_brain.available()

    def _claude(self):
        if self.brain is None:
            import sys as _sys

            from .claude_brain import ClaudeBrain
            from .mcp_setup import server_command

            b = self.bridge
            cmd = server_command()
            self.brain = ClaudeBrain(on_step=lambda n, a: b.cc_step.emit(n, a), on_reply=b.reply_ready.emit,
                                     on_error=b.error_raised.emit, mcp_command=cmd,
                                     model=self.settings.claude_code_model)
        return self.brain

    def _cc_submit(self, text: str) -> None:
        self._last_request = text
        self.overlay.add_step(tr("cc.thinking"))
        self.overlay.set_state("thinking", "")
        try:
            self._claude().submit(text)
        except Exception as e:
            self.overlay.set_state("error", str(e))

    def _on_cc_step(self, name: str, args: dict) -> None:
        from .claude_brain import describe_tool

        self.overlay.add_step(describe_tool(name, args, tr, strings.quoted))
        self.overlay.set_state("acting", "")
        if self.overlay.isVisible():
            self.overlay.raise_()

    def _stop_all(self) -> None:
        if self.brain is not None and self.brain.busy:
            self.brain.stop()
            self.overlay.set_state("listening" if self.voice else "idle", "")
        self.session.stop()

    def _needs_key(self) -> bool:
        if self._has_agent_key() or self._use_claude_code():
            return False
        self.overlay.show_no_key()  # explain, instead of an error from the provider's library
        return True

    def _on_typed(self, text: str) -> None:
        if self._needs_key():
            return
        self.glow.clear_marks()  # a new request: the old on-screen notes go
        files = self.overlay.take_files()
        if files and not text:
            text = tr("files.only")
        self._give_focus_back()
        if self._use_claude_code():
            full = text + "".join(f"\n(Attached file: {f})" for f in files)
            if self.brain is not None and self.brain.busy:
                self.brain.correct(full)  # typed while it works: a live correction
                return
            self._cc_submit(full)
            return
        self.session.submit(text, files)

    def _warm_up_speech(self, model: str) -> None:
        """Load the local speech model in the background (downloading it the first time)."""
        import threading

        from . import localstt

        def work():
            try:
                localstt.load(model, on_status=self.bridge.note_added.emit)
            except Exception as e:
                self.bridge.voice_error.emit(f"Speech model: {e}")

        threading.Thread(target=work, name="freefall-speech-model", daemon=True).start()

    def _on_heard_partial(self, text: str) -> None:
        """Words appear in the bar while the user is still speaking; with Claude Code the work
        starts on them at once, without waiting for the user to finish."""
        if not self.overlay.isVisible():
            return
        if self.session.busy:
            self.overlay.input.setPlaceholderText(text[-120:])
        else:
            self.overlay.show_listening(text)
        if self.settings.act_while_speaking and self._use_claude_code():
            self._live_partial(text)

    LIVE_MIN_WORDS = 3  # enough words to start on
    LIVE_EVERY_S = 1.2  # how often the growing sentence goes to Claude Code

    def _live_partial(self, text: str) -> None:
        import time as _time

        text = text.strip()
        now = _time.monotonic()
        if self._live_text and now - self._live_seen > 4.0:
            self._live_text = ""  # a new sentence (the last one ended without a final transcript)
        self._live_seen = now
        if len(text.split()) < self.LIVE_MIN_WORDS or text == self._live_text:
            return
        if self._live_text and now - self._live_at < self.LIVE_EVERY_S:
            return
        first = not self._live_text
        self._live_text, self._live_at = text, now
        if first:
            if self._needs_key():
                return
            self.glow.clear_marks()
            self._give_focus_back()
            from .claude_brain import LIVE_START

            if self.brain is not None and self.brain.busy:
                self.brain.correct(LIVE_START + text)
            else:
                self._cc_submit(LIVE_START + text)
        else:
            from .claude_brain import LIVE_MORE

            self._claude().correct(LIVE_MORE + text, prefix="")

    def _on_heard(self, text: str) -> None:
        if not self.overlay.isVisible():
            return
        if self.session.busy and not self.settings.listen_while_working:
            return
        if not self.session.busy and self._needs_key():
            return
        if not self.session.busy:
            self.overlay.show_listening(text)
        self._give_focus_back()  # spoken, too: the keys go to the user's app, not to the bar
        if self._use_claude_code():
            import time as _time

            started = bool(self._live_text) and _time.monotonic() - self._live_seen < 6.0
            self._live_text = ""
            if started:  # the work already started on the first words: now the whole sentence
                from .claude_brain import LIVE_DONE

                self.overlay.show_user(text)
                self._claude().correct(LIVE_DONE + text, prefix="")
                return
            if self.brain is not None and self.brain.busy:
                # said while it works: a live correction, taken at its next step (nothing restarts)
                self.overlay.show_user(text)
                self.brain.correct(text)
                return
            self._cc_submit(text)
            return
        self.session.submit(text, self.overlay.take_files())

    def _on_user_input(self, kind: str) -> None:
        if self.settings.pause_on_user_input:
            self.session.pause(tr("takeover"))

    def _on_speed(self, key: str) -> None:
        self.settings.speed = key
        self.settings.save()

    # ---------------------------------------------------------------- voice

    def _on_level(self, level: float) -> None:
        self.overlay.set_level(level)
        for fn in list(self._level_listeners):
            fn(level)

    def _set_voice(self, on: bool) -> None:
        if on and self.voice is None:
            try:
                transcriber = make_transcriber(
                    self.settings.transcriber,
                    openai_key=get_api_key("openai"),
                    elevenlabs_key=get_api_key("elevenlabs"),
                    elevenlabs_model=self.settings.elevenlabs_stt_model,
                    openai_model=self.settings.transcription_model,
                    local_model=self.settings.local_whisper_model,
                )
            except Exception:
                transcriber = None
            if transcriber is None:
                self.overlay.set_mic(False)
                self.overlay.show_detail(tr("voice.unavailable"))
                return
            b = self.bridge
            self.voice = VoiceListener(
                transcriber, on_text=b.heard.emit, on_level=b.mic_level.emit,
                on_speaking=b.mic_speaking.emit, on_error=b.voice_error.emit,
                language=self.settings.language, on_partial=b.heard_partial.emit,
            )
            if getattr(transcriber, "live", False):
                self._warm_up_speech(transcriber.model)
            try:
                self.voice.start()
            except Exception as e:
                self.voice = None
                self.overlay.set_mic(False)
                self.overlay.show_detail(tr("voice.mic_error", e=e))
                return
            self.overlay.set_mic(True)
        elif not on and self.voice is not None:
            self.voice.stop()
            self.voice = None
            self.overlay.set_mic(False)

    def _on_mic_speaking(self, speaking: bool) -> None:
        if speaking and not self.session.busy and self.overlay.isVisible():
            self.overlay.show_listening("")

    def _on_speaking_reply(self, busy: bool) -> None:
        if self.voice is not None:
            self.voice.mute(busy)  # don't transcribe our own voice

    # ---------------------------------------------------------------- state

    def _on_state(self, state: str, detail: str) -> None:
        if state == "idle" and self.voice is not None and not detail:
            state = "listening"
        if state in ("done",):
            self.glow.set_state(state)
            self.hooks.arm(False)
            return  # the reply card is shown by _on_reply
        self.overlay.set_state(state, detail)
        self.glow.set_state(state)
        if self.overlay.isVisible():
            self.overlay.raise_()  # keep the bar above the full-screen glow layer
        self.hooks.arm(state in WORKING)
        if state in WORKING:
            self.speaker.stop()

    def _on_reply(self, text: str) -> None:
        # A conversation, not a finished job: show the answer and stay ready for the next thing.
        self.overlay.set_state("listening" if self.voice else "idle")
        self.overlay.show_reply(text)
        if self.settings.speak_replies:
            self.speaker.say(text)

    def _on_confirm(self, summary: str) -> None:
        self.overlay.show_confirm(summary)
        self.tray.showMessage(tr("confirm.tray_title"), summary, QSystemTrayIcon.Information, 4000)

    def _new_conversation(self) -> None:
        if self.brain is not None:
            self.brain.new_conversation()
        self.session.new_conversation()
        self.overlay.show_reply("")
        self.overlay.set_state("listening" if self.voice else "idle")

    # ------------------------------------------------------------- settings

    def open_settings(self) -> None:
        if self._settings_win is not None and self._settings_win.isVisible():
            self._settings_win.raise_()
            self._settings_win.activateWindow()
            return
        import mss

        with getattr(mss, "MSS", mss.mss)() as sct:
            monitors = [f"{i} · {m['width']}×{m['height']}" for i, m in enumerate(sct.monitors[1:], 1)]
        self._settings_win = SettingsWindow(self.settings, monitors)
        self._settings_win.changed.connect(self._apply_setting)
        self._settings_win.check_updates_clicked.connect(lambda: self.check_updates(True))
        self._settings_win.show()
        self._hide_from_agent(self._settings_win)

    def _apply_setting(self, s: Settings, key: str) -> None:
        self.settings = s
        if key == "monitor":
            self.capturer.monitor_index = s.monitor
            self._place_windows()
        elif key == "blocked_apps":
            self.executor.blocked = {a.lower() for a in s.blocked_apps}
        elif key == "max_steps":
            self.session.max_steps = s.max_steps
        elif key == "pipeline_actions":
            self.session.pipeline = s.pipeline_actions
        elif key == "ui_automation":
            self.executor.ui_enabled = s.ui_automation
        elif key == "keep_action_log":
            self.log.enabled = s.keep_action_log
        elif key == "pause_on_user_input":
            self.hooks.takeover_enabled = s.pause_on_user_input
        elif key == "return_cursor":
            self.executor.return_cursor = s.return_cursor
        elif key == "background_pointer":
            self.executor.background_pointer = s.background_pointer
        elif key == "mouse_speed":
            self._apply_mouse_speed(s.mouse_speed)
        elif key == "typing_style":
            self.executor.typing_style = s.typing_style
        elif key == "model" and self.brain is not None:
            self.brain.model = s.claude_code_model
            self.brain.new_conversation()  # the next request starts Claude Code with the new model
        elif key == "browser_text_first":
            self.session.browser_text_first = s.browser_text_first
        elif key == "speed":
            self.overlay.speed.set_speed(s.speed)
        elif key == "ui_language":
            self._offer_restart()
        if key in BACKEND_KEYS:
            # backend-affecting changes start a fresh conversation
            self.session.new_conversation()
            self.session.backend = None
        if key in VOICE_KEYS and self.voice is not None:
            self._set_voice(False)
            self._set_voice(True)
        if key in TTS_KEYS:
            self._configure_speaker()

    def _configure_speaker(self) -> None:
        s = self.settings
        key = get_api_key("elevenlabs")
        engine = "elevenlabs" if (s.tts_engine == "elevenlabs" or (s.tts_engine == "auto" and key)) else "windows"
        self.speaker.configure(engine=engine, elevenlabs_key=key, voice_id=s.elevenlabs_voice_id,
                               model=s.elevenlabs_tts_model, language=s.language)

    def log_error(self, text: str) -> None:
        try:
            self.log.write("voice_error", text=text)
        except Exception:
            pass

    # ------------------------------------------------------------ self-test

    def run_selftest(self) -> None:
        """Run the self-test off the UI thread and show the report."""
        import threading

        from .selftest import collect, report, report_path

        self.tray.showMessage(tr("selftest.title"), tr("selftest.running"), QSystemTrayIcon.Information, 3000)

        def work():
            try:
                text = report(collect())
            except Exception as e:
                text = f"[FAIL] self-test: {type(e).__name__}: {e}"
            try:
                report_path().write_text(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + text + "\n", encoding="utf-8")
            except OSError:
                pass
            self.bridge.selftest_done.emit(text)

        threading.Thread(target=work, name="freefall-selftest", daemon=True).start()

    # -------------------------------------------------------------- updates

    def check_updates(self, interactive: bool = True) -> None:
        """Look for a newer version off the UI thread; `interactive` reports every outcome."""
        import threading

        from . import updater

        def work():
            res: dict = {"interactive": interactive}
            try:
                repo = None if updater.is_frozen() else updater.source_dir()
                if repo:
                    res.update(kind="source", repo=repo, behind=updater.source_behind(repo))
                else:
                    res.update(kind="release", info=updater.check(get_api_key("github")))
            except updater.UpdateError as e:
                res["error"] = str(e)
            except Exception as e:
                res["error"] = f"{type(e).__name__}: {e}"
            self.bridge.update_result.emit(res)

        threading.Thread(target=work, name="freefall-update-check", daemon=True).start()

    def _on_update_result(self, res: dict) -> None:
        from PySide6.QtWidgets import QMessageBox

        from . import updater

        interactive = res.get("interactive")
        title = tr("upd.title")
        if "error" in res:
            if interactive:
                msg = tr("upd.private") if res["error"] == "private" else tr("upd.error", e=res["error"])
                QMessageBox.warning(None, title, msg)
            return
        if res["kind"] == "source":
            if not res["behind"]:
                if interactive:
                    QMessageBox.information(None, title, tr("upd.latest", cur=updater.current_label()))
                return
            if QMessageBox.question(None, title, tr("upd.source_behind", n=res["behind"])) == QMessageBox.Yes:
                self._update_source(res["repo"])
            return
        info = res.get("info")
        if info is None:
            if interactive:
                QMessageBox.information(None, title, tr("upd.latest", cur=updater.current_label()))
            return
        if not interactive:
            self._pending_update = info
            try:
                self.tray.messageClicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.tray.messageClicked.connect(lambda: self._ask_install(self._pending_update))
            self.tray.showMessage(title, tr("upd.tray", new=info.label()), QSystemTrayIcon.Information, 10000)
            return
        self._ask_install(info)

    def _ask_install(self, info) -> None:
        import threading

        from PySide6.QtWidgets import QMessageBox

        from . import updater

        if info is None:
            return
        text = tr("upd.available", new=info.label(), cur=updater.current_label())
        if QMessageBox.question(None, tr("upd.title"), text) != QMessageBox.Yes:
            return
        self.tray.showMessage(tr("upd.title"), tr("upd.downloading"), QSystemTrayIcon.Information, 4000)

        def work():
            try:
                path = updater.download(info, get_api_key("github"))
            except Exception as e:
                self.bridge.update_result.emit({"interactive": True, "error": str(e)})
                return
            self.bridge.update_downloaded.emit(path)

        threading.Thread(target=work, name="freefall-update-download", daemon=True).start()

    def _install_update(self, path: str) -> None:
        from . import updater

        self.session.stop()
        updater.install(path)  # the installer closes FreeFall, updates it and starts it again
        QTimer.singleShot(300, self.quit)

    def _update_source(self, repo: str) -> None:
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QMessageBox

        from . import updater

        try:
            updater.source_update(repo)
        except Exception as e:
            QMessageBox.warning(None, tr("upd.title"), tr("upd.error", e=e))
            return
        QMessageBox.information(None, tr("upd.title"), tr("upd.source_done"))
        QProcess.startDetached(sys.executable, ["-m", "freefall"], repo)
        self.quit()

    def _apply_mouse_speed(self, speed: str) -> None:
        from .config import mouse_travel_s

        travel = mouse_travel_s(speed)
        self.executor.travel_s = travel
        self.glow.travel_s = travel

    def connect_agents(self) -> None:
        """Add FreeFall to the MCP settings of the AI agents installed here."""
        from PySide6.QtWidgets import QMessageBox

        from .mcp_setup import report, setup

        try:
            text = report(setup())
        except Exception as e:
            text = f"{type(e).__name__}: {e}"
        box = QMessageBox(QMessageBox.Information, tr("agents.title"), tr("agents.lead") + "\n\n" + text)
        box.setLayoutDirection(Qt.LeftToRight)
        box.exec()

    def _offer_restart(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        strings.set_language(self.settings.ui_language)  # ask in the new language
        box = QMessageBox(QMessageBox.Information, "FreeFall", tr("st.restart_lang"))
        box.setLayoutDirection(strings.direction())
        now = box.addButton(tr("st.restart_now"), QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is now:
            self.restart()

    def restart(self) -> None:
        """Start a fresh FreeFall and quit this one (used to switch the language)."""
        from PySide6.QtCore import QProcess

        self.settings.save()
        if getattr(sys, "frozen", False):
            QProcess.startDetached(sys.executable, [])
        else:
            QProcess.startDetached(sys.executable, ["-m", "freefall"])
        self.quit()

    def _show_selftest(self, text: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(QMessageBox.Information, tr("selftest.title"), text)
        box.setLayoutDirection(Qt.LeftToRight)
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.exec()

    def _apply_all(self, s: Settings) -> None:
        for key in ("monitor", "blocked_apps", "max_steps", "pipeline_actions", "ui_automation", "return_cursor",
                    "mouse_speed",
                    "keep_action_log", "pause_on_user_input", "speed", "provider", "language"):
            self._apply_setting(s, key)

    def _open_logs(self) -> None:
        import os

        path = app_dir() / "logs"
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]


def setup_ui(app: QApplication, settings: Settings) -> None:
    """Language, fonts and theme: shared by the app, onboarding and tests."""
    strings.set_language(settings.ui_language)
    family = theme.load_fonts()
    theme.FONT_FAMILY = family
    f = QFont()
    f.setFamilies(theme.families())
    f.setPixelSize(14)
    app.setFont(f)
    app.setLayoutDirection(strings.direction())
    theme.manager().set_setting(settings.theme)


def run() -> int:
    winutil.set_dpi_awareness()
    app = QApplication(sys.argv)
    app.setApplicationName("FreeFall")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    settings = Settings.load()
    setup_ui(app, settings)
    ctl = Controller(app, settings)
    ctl.start()
    return app.exec()
