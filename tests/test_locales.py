"""Every interface language: complete, placeholders intact, and the UI builds in it."""

import json
import re
from pathlib import Path

import pytest

from freefall.ui import strings

LOCALES = Path(strings.LOCALES)
EN = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def test_every_language_has_a_complete_table():
    for code in strings.LANGUAGES:
        path = LOCALES / f"{code}.json"
        assert path.exists(), f"missing {path.name}"
        table = json.loads(path.read_text(encoding="utf-8"))
        assert set(table) == set(EN), f"{code}: {sorted(set(table) ^ set(EN))[:10]}"
        for key, en in EN.items():
            assert set(PLACEHOLDER.findall(table[key])) == set(PLACEHOLDER.findall(en)), f"{code}.{key}"
            assert table[key].strip(), f"{code}.{key} is empty"


def test_resolve_and_direction():
    assert strings.resolve("ar") == "ar" and strings.is_rtl("ar") and strings.is_rtl("he")
    assert not strings.is_rtl("ja")
    assert strings.resolve("auto") in strings.LANGUAGES
    items = strings.language_items()
    assert items[0][0] == "auto" and ("zh", "简体中文") in items


@pytest.mark.parametrize("code", list(strings.LANGUAGES))
def test_ui_builds_in_every_language(code):
    from PySide6.QtWidgets import QApplication

    from freefall.actions import Action
    from freefall.config import Settings
    from freefall.ui.describe import describe
    from freefall.ui.onboarding import Onboarding
    from freefall.ui.overlay import Overlay
    from freefall.ui.settings_dialog import SettingsWindow

    app = QApplication.instance() or QApplication([])
    strings.set_language(code)
    try:
        assert strings.tr("title.idle")
        assert describe(Action("type", text="hello")) != "Type \"hello\"" or code == "en"
        for w in (Onboarding(Settings(ui_language=code)), SettingsWindow(Settings(ui_language=code), ["1"]),
                  Overlay("default")):
            w.show()
            app.processEvents()
            w.close()
    finally:
        strings.set_language("he")
