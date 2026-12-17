"""User-facing strings, one JSON table per language in freefall/locales.

English is the reference: a key missing from another table falls back to it.
`ui_language` may be "auto": the Windows display language, if we have it.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt

LOCALES = Path(__file__).resolve().parent.parent / "locales"

# code -> (native name, right-to-left)
LANGUAGES: dict[str, tuple[str, bool]] = {
    "en": ("English", False),
    "he": ("עברית", True),
    "ar": ("العربية", True),
    "ru": ("Русский", False),
    "es": ("Español", False),
    "zh": ("简体中文", False),
    "ja": ("日本語", False),
    "fr": ("Français", False),
    "de": ("Deutsch", False),
    "pt": ("Português", False),
    "it": ("Italiano", False),
    "ko": ("한국어", False),
    "tr": ("Türkçe", False),
}

_lang = "en"


@lru_cache(maxsize=None)
def table(code: str) -> dict[str, str]:
    try:
        return json.loads((LOCALES / f"{code}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def system_language() -> str:
    """The Windows display language, if FreeFall has it; otherwise English."""
    from PySide6.QtCore import QLocale

    for name in QLocale.system().uiLanguages():
        code = name.replace("_", "-").split("-")[0].lower()
        if code == "iw":
            code = "he"
        if code in LANGUAGES:
            return code
    return "en"


def resolve(lang: str) -> str:
    if lang in LANGUAGES:
        return lang
    return system_language()  # "auto" or unknown


def set_language(lang: str) -> None:
    global _lang
    _lang = resolve(lang)


def language() -> str:
    return _lang


def is_rtl(lang: str | None = None) -> bool:
    return LANGUAGES.get(lang or _lang, ("", False))[1]


def direction() -> Qt.LayoutDirection:
    return Qt.RightToLeft if is_rtl() else Qt.LeftToRight


def language_items(auto_label: bool = True) -> list[tuple[str, str]]:
    """(code, native name) for a language picker; "auto" first."""
    items = [(code, name) for code, (name, _rtl) in LANGUAGES.items()]
    return ([("auto", tr("lang.auto"))] if auto_label else []) + items


def tr(key: str, **kw) -> str:
    s = table(_lang).get(key) or table("en").get(key) or key
    return s.format(**kw) if kw else s


def quoted(text: str) -> str:
    # the quoted text keeps its own direction (an English name inside Hebrew, or the reverse)
    return tr("fmt.quote", text=isolate(text))


def _rtl_char(c: str) -> bool:
    return "\u0590" <= c <= "\u08ff" or "\ufb1d" <= c <= "\ufdff" or "\ufe70" <= c <= "\ufeff"


def isolate(text: str) -> str:
    """Wrap text that runs the other way than the interface (an English name inside Hebrew,
    or the reverse) in a Unicode first-strong isolate, so the sentence around it stays in order."""
    if not text:
        return text
    rtl_ui = is_rtl()
    letters = [c for c in text if c.isalpha()]
    other = any((not _rtl_char(c)) if rtl_ui else _rtl_char(c) for c in letters)
    return f"\u2068{text}\u2069" if other else text


# Backwards compatibility for code and tests that read the tables directly.
HE = table("he")
EN = table("en")
