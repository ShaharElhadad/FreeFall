"""User settings, stored as JSON in %APPDATA%\\FreeFall (or ~/.config/freefall)."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

APP_NAME = "Freefall"  # settings folder; kept so existing settings stay
KEYRING_SERVICE = "Freefall"  # saved API keys; kept so they stay


def app_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


MOUSE_TRAVEL_S = {"deliberate": 0.45, "balanced": 0.16, "fast": 0.0}  # how long the agent's pointer glides


def mouse_travel_s(speed: str) -> float:
    return MOUSE_TRAVEL_S.get(speed, MOUSE_TRAVEL_S["balanced"])


DEFAULT_BLOCKED_APPS = [
    "1password.exe",
    "bitwarden.exe",
    "keepass.exe",
    "keepassxc.exe",
    "lastpass.exe",
    "dashlane.exe",
]


@dataclass
class Settings:
    # Interface
    theme: str = "light"  # "light" | "dark" | "system"
    ui_language: str = "auto"  # "auto" (the Windows language) or a code from ui.strings.LANGUAGES
    onboarded: bool = False

    # AI backend
    provider: str = "anthropic"  # "anthropic" | "openai"
    anthropic_model: str = "claude-opus-5-5"
    openai_model: str = "gpt-5.4"
    speed: str = "default"  # "default" | "fast" | "fastest"

    # Screen
    monitor: int = 1  # mss index: 1 = primary monitor
    attach_screenshot_after_actions: bool = True
    ui_automation: bool = True  # read the accessibility tree (buttons, fields, values)
    pipeline_actions: bool = True  # run each action as soon as the model emits it

    # Voice
    voice_enabled: bool = True
    transcriber: str = "auto"  # "auto" | "elevenlabs" | "openai" | "local" | "off"
    transcription_model: str = "gpt-4o-transcribe"
    local_whisper_model: str = "large-v3-turbo"  # faster-whisper model (or a Hugging Face id)
    language: str = ""  # ISO code such as "he" or "en"; empty = auto-detect
    listen_while_working: bool = True  # speak to interrupt and redirect
    act_while_speaking: bool = True  # with Claude Code: start on the first words, don't wait for the end
    speak_replies: bool = False  # read the final answer aloud
    tts_engine: str = "auto"  # "auto" (ElevenLabs when a key is set) | "elevenlabs" | "windows"
    elevenlabs_stt_model: str = "scribe_v3"
    elevenlabs_tts_model: str = "eleven_v3"
    elevenlabs_voice_id: str = ""  # empty: the account's first voice

    # Control & safety
    hotkey_summon: str = "ctrl+space"
    claude_code_model: str = "claude-sonnet-5-5"  # the bar's brain when it works through Claude Code ("" = Claude Code's own choice)
    typing_style: str = "type"  # desktop apps on Windows: "type" (letter by letter, checked) or "paste"
    pause_on_user_input: bool = False  # a physical click or keypress pauses the agent
    live_view: bool = True  # watch the screen while acting (what happened in between, settle detection)
    browser_text_first: bool = True  # in browsers, read pages as text instead of screenshots
    mouse_speed: str = "balanced"  # "deliberate" (easy to follow) | "balanced" | "fast"
    background_pointer: bool = True  # click without moving the user's cursor, where apps allow it
    return_cursor: bool = True  # give the mouse back to the user after each agent action
    confirm_sensitive_actions: bool = True
    blocked_apps: list[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED_APPS))
    max_steps: int = 0  # 0 = no limit

    # Privacy
    keep_action_log: bool = True  # text-only log; screenshots and audio are never written

    check_updates: bool = True  # look for a newer version at startup

    settings_version: int = 5

    @classmethod
    def path(cls) -> Path:
        return app_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        try:
            raw = json.loads(cls.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        if raw.get("settings_version", 1) < 2:
            # v2: tasks run until done; the old 200-step default no longer applies.
            if raw.get("max_steps") == 200:
                raw["max_steps"] = 0
            raw["settings_version"] = 2
        if raw.get("settings_version", 2) < 3:
            # v3: the agent has its own pointer; the user's clicks no longer pause it.
            raw["pause_on_user_input"] = False
            raw["settings_version"] = 3
        if raw.get("settings_version", 3) < 4:
            # v4: local transcription by default, with the multilingual turbo model.
            if raw.get("local_whisper_model") in (None, "small"):
                raw["local_whisper_model"] = "large-v3-turbo"
            raw["settings_version"] = 4
        if raw.get("settings_version", 4) < 5:
            # v5: ctrl+space summons FreeFall; ctrl+alt+space also opens the Claude app's quick entry.
            if raw.get("hotkey_summon") in (None, "ctrl+alt+space"):
                raw["hotkey_summon"] = "ctrl+space"
            raw["settings_version"] = 5
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self) -> None:
        self.path().write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


# --- API keys -------------------------------------------------------------
# Keys come from the environment first, then the Windows Credential Manager
# (via keyring). They are never written to settings.json.


def get_api_key(provider: str) -> str | None:
    env = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY",
           "github": "GITHUB_TOKEN"}[provider]
    if os.environ.get(env):
        return os.environ[env]
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, provider)
    except Exception:
        return None


def set_api_key(provider: str, value: str | None) -> None:
    import keyring

    if value:
        keyring.set_password(KEYRING_SERVICE, provider, value)
    else:
        try:
            keyring.delete_password(KEYRING_SERVICE, provider)
        except Exception:
            pass
