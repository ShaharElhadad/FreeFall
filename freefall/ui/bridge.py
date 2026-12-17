"""Thread-safe bridge from worker threads to the Qt UI thread."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..session import SessionEvents, State


class Bridge(QObject, SessionEvents):
    state_changed = Signal(str, str)
    user_said = Signal(str)
    note_added = Signal(str)
    reply_delta_added = Signal(str)
    reply_ready = Signal(str)
    action_started = Signal(str)
    confirm_requested = Signal(str)
    error_raised = Signal(str)
    point = Signal(int, int, str)
    annotate = Signal(list, bool)

    mic_level = Signal(float)
    mic_speaking = Signal(bool)
    heard = Signal(str)
    heard_partial = Signal(str)  # live preview while the user speaks
    voice_error = Signal(str)

    hotkey = Signal()
    escape = Signal()
    user_input = Signal(str)
    selftest_done = Signal(str)
    update_result = Signal(object)
    update_downloaded = Signal(str)
    cc_step = Signal(str, object)  # Claude Code used one of FreeFall's tools (from its reader thread)

    # SessionEvents ---------------------------------------------------------
    def state(self, state: State, detail: str = "") -> None:
        self.state_changed.emit(state.value, detail)

    def user(self, text: str) -> None:
        self.user_said.emit(text)

    def note(self, text: str) -> None:
        self.note_added.emit(text)

    def reply_delta(self, text: str) -> None:
        self.reply_delta_added.emit(text)

    def reply(self, text: str) -> None:
        self.reply_ready.emit(text)

    def action(self, description: str) -> None:
        self.action_started.emit(description)

    def confirm_request(self, summary: str) -> None:
        self.confirm_requested.emit(summary)

    def error(self, message: str) -> None:
        self.error_raised.emit(message)
