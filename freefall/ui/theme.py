"""Colour tokens, fonts and light/dark switching.

Token names and values mirror the "FreeFall / Color" variable collection in
the Figma design file (Light and Dark modes).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication

FONT_FAMILY = "Heebo"
_ASSETS = Path(__file__).resolve().parent.parent / "assets"


def _c(hex_: str, alpha: float = 1.0) -> QColor:
    c = QColor(hex_)
    c.setAlphaF(alpha)
    return c


@dataclass(frozen=True)
class Theme:
    name: str  # "light" | "dark"
    bg_capsule: QColor
    bg_card: QColor
    bg_group: QColor
    bg_row: QColor
    bg_control: QColor
    bg_fab: QColor
    bg_track: QColor
    bg_secondary_button: QColor
    text_primary: QColor
    text_secondary: QColor
    text_muted: QColor
    icon_primary: QColor
    icon_muted: QColor
    hairline: QColor
    brand: QColor
    on_brand: QColor
    attention: QColor
    success: QColor
    error: QColor

    @property
    def dark(self) -> bool:
        return self.name == "dark"


LIGHT = Theme(
    name="light",
    bg_capsule=_c("#FFFFFF", 0.94), bg_card=_c("#FFFFFF", 0.97), bg_group=_c("#E8F0FE", 0.75),
    bg_row=_c("#FFFFFF"), bg_control=_c("#0F1B3D", 0.06), bg_fab=_c("#FFFFFF", 0.96),
    bg_track=_c("#E8F0FE"), bg_secondary_button=_c("#FFFFFF"),
    text_primary=_c("#0F1B3D"), text_secondary=_c("#6F7890"), text_muted=_c("#98A1B5"),
    icon_primary=_c("#0F1B3D"), icon_muted=_c("#A3ABBD"), hairline=_c("#E3E8F2"),
    brand=_c("#2F6FEB"), on_brand=_c("#FFFFFF"),
    attention=_c("#F28A1E"), success=_c("#1F9D66"), error=_c("#E5484D"),
)
DARK = Theme(
    name="dark",
    bg_capsule=_c("#121722", 0.94), bg_card=_c("#161C28", 0.97), bg_group=_c("#FFFFFF", 0.06),
    bg_row=_c("#FFFFFF", 0.07), bg_control=_c("#FFFFFF", 0.12), bg_fab=_c("#121722", 0.94),
    bg_track=_c("#22304D"), bg_secondary_button=_c("#FFFFFF", 0.08),
    text_primary=_c("#F2F4F8"), text_secondary=_c("#9AA3B8"), text_muted=_c("#6B7489"),
    icon_primary=_c("#F2F4F8"), icon_muted=_c("#5C6479"), hairline=_c("#FFFFFF", 0.10),
    brand=_c("#4C84F0"), on_brand=_c("#FFFFFF"),
    attention=_c("#F59A3A"), success=_c("#2BB07A"), error=_c("#F0616A"),
)

# Status "blooms": the colour *is* the meaning, identical in both themes.
BLOOMS: dict[str, tuple[str, str]] = {
    "idle": ("#5A6274", "#2A3040"),
    "ai": ("#9EC0FF", "#2F6FEB"),
    "attention": ("#FFD3A8", "#F28A1E"),
    "good": ("#C9F0A8", "#1F9D66"),
    "conflict": ("#FFC9D3", "#E5484D"),
    "calm": ("#D6E6FF", "#5B93F5"),
}

# Which bloom (and glow colour) each session state uses.
STATE_BLOOM = {
    "idle": "idle", "listening": "ai", "thinking": "ai", "acting": "ai",
    "confirming": "attention", "paused": "calm", "done": "good", "error": "conflict",
}

VOICE_GRADIENT = ("#5B93F5", "#2F6FEB")


def css(c: QColor) -> str:
    return f"rgba({c.red()},{c.green()},{c.blue()},{c.alphaF():.3f})"


def load_fonts() -> str:
    """Register the bundled Heebo font. Returns the family name to use."""
    path = _ASSETS / "fonts" / "Heebo-Variable.ttf"
    if path.exists():
        fid = QFontDatabase.addApplicationFont(str(path))
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if fams:
            return fams[0]
    return FONT_FAMILY


# Heebo covers Latin and Hebrew. Other scripts use the matching Windows UI font
# first, so a line never mixes two typefaces.
SCRIPT_FONTS = {
    "ar": ["Segoe UI", "Tahoma"],
    "ru": ["Segoe UI"],
    "zh": ["Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC"],
    "ja": ["Yu Gothic UI", "Meiryo UI", "Noto Sans CJK JP"],
    "ko": ["Malgun Gothic", "Noto Sans CJK KR"],
}


def families() -> list[str]:
    from .strings import language

    return SCRIPT_FONTS.get(language(), []) + [FONT_FAMILY, "Segoe UI"]


def font(size: float, weight: QFont.Weight = QFont.Normal) -> QFont:
    f = QFont()
    f.setFamilies(families())
    f.setPixelSize(round(size))
    f.setWeight(weight)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def system_is_dark() -> bool:
    app = QGuiApplication.instance()
    if app is not None:
        try:
            scheme = app.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return True
            if scheme == Qt.ColorScheme.Light:
                return False
        except AttributeError:
            pass
    if sys.platform == "win32":  # pragma: no cover
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
        except OSError:
            pass
    return False


def resolve(setting: str) -> Theme:
    if setting == "dark":
        return DARK
    if setting == "light":
        return LIGHT
    return DARK if system_is_dark() else LIGHT


class ThemeManager(QObject):
    """Holds the active theme; widgets listen to `changed` and restyle."""

    changed = Signal(object)

    def __init__(self, setting: str = "light"):
        super().__init__()
        self.setting = setting
        self.theme = resolve(setting)
        app = QGuiApplication.instance()
        if app is not None:
            try:
                app.styleHints().colorSchemeChanged.connect(lambda *_: self._refresh())
            except AttributeError:
                pass

    def set_setting(self, setting: str) -> None:
        self.setting = setting
        self._refresh(force=True)

    def _refresh(self, force: bool = False) -> None:
        new = resolve(self.setting)
        if force or new is not self.theme:
            self.theme = new
            self.changed.emit(new)


_manager: ThemeManager | None = None


def manager() -> ThemeManager:
    global _manager
    if _manager is None:
        _manager = ThemeManager()
    return _manager


def current() -> Theme:
    return manager().theme
