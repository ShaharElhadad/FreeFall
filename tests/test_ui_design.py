"""The redesigned UI: themes, RTL, bar states, cards, onboarding and settings (offscreen)."""

import pytest

pytest.importorskip("PySide6.QtWidgets")
try:
    from PySide6.QtWidgets import QApplication
except ImportError as e:  # missing system GL libs
    pytest.skip(str(e), allow_module_level=True)

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from freefall.actions import Action
from freefall.config import Settings
from freefall.ui import strings, theme


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    from freefall.app import setup_ui

    setup_ui(a, Settings(ui_language="he"))
    yield a


@pytest.fixture(params=["light", "dark"])
def mode(request, app):
    theme.manager().set_setting(request.param)
    yield request.param
    theme.manager().set_setting("light")


def test_font_and_direction(app):
    assert theme.FONT_FAMILY == "Heebo"
    assert app.layoutDirection() == Qt.RightToLeft
    assert strings.tr("title.confirming") == "ממתין לאישור"


def test_theme_tokens_match_figma():
    # the colours of the "ff" logo: ink, white and lime
    assert theme.LIGHT.brand.name() == "#121214" and theme.LIGHT.on_brand.name() == "#ffffff"
    assert theme.DARK.brand.name() == "#c6f432" and theme.DARK.on_brand.name() == "#121214"
    assert theme.BLOOMS["ai"][1] == theme.LIME_DEEP and theme.VOICE_GRADIENT[0] == theme.LIME
    assert theme.BLOOMS["idle"][1] == "#26272B"  # the dark idle circle


def test_bar_states_render(app, mode):
    from freefall.ui.overlay import Overlay

    o = Overlay("fast")
    o.show()
    o.show_user("תשלח לדנה מייל שאני מאחר בעשר דקות")
    for state in ("idle", "listening", "thinking", "acting", "paused", "error"):
        o.set_state(state, "פרט" if state == "error" else "")
        img = o.grab()
        assert img.width() >= 280 and img.height() >= 52, state
    o.set_state("acting")
    for d in ("פתיחת הדואר", "הקלדה: ״היי״", "לחיצה"):
        o.add_step(d)
    # while it works, the presence label under the pill says what it is doing now
    assert o.presence.isVisibleTo(o) and o.title.text() == "לחיצה" and o.stop.isVisibleTo(o)
    o.show_confirm("לשלוח את המייל לדנה כהן?")
    assert o.card.isVisible()
    o.show_reply("המייל נשלח.")
    assert o.card.isVisible()
    o.show_listening("פתח את הדואר")
    o.set_level(0.8)
    o.close()


def test_stop_only_enabled_while_working(app):
    from freefall.ui.overlay import Overlay

    o = Overlay()
    o.set_state("idle")
    assert not o.stop.isEnabled()
    o.set_state("acting")
    assert o.stop.isEnabled()


def test_slide_to_act_confirms_when_dragged_fully(app):
    from freefall.ui.widgets import SlideToAct

    s = SlideToAct("החלק כדי לאשר")
    s.setLayoutDirection(Qt.RightToLeft)
    s.resize(400, 64)
    s.show()
    got = []
    s.confirmed.connect(lambda: got.append(1))
    k = s._knob().center().toPoint()
    QTest.mousePress(s, Qt.LeftButton, Qt.NoModifier, k)
    QTest.mouseMove(s, QPoint(k.x() - 150, k.y()))
    QTest.mouseRelease(s, Qt.LeftButton, Qt.NoModifier, QPoint(k.x() - 150, k.y()))
    assert got == []  # half way: springs back
    QTest.mousePress(s, Qt.LeftButton, Qt.NoModifier, k)
    QTest.mouseMove(s, QPoint(k.x() - 380, k.y()))
    QTest.mouseRelease(s, Qt.LeftButton, Qt.NoModifier, QPoint(k.x() - 380, k.y()))
    assert got == [1]


def test_segmented_rtl_places_first_option_on_the_right(app):
    from freefall.ui.widgets import Segmented

    seg = Segmented([("light", "בהיר"), ("dark", "כהה")], "light")
    seg.setLayoutDirection(Qt.RightToLeft)
    r_light, r_dark = seg._rects()
    assert r_light.x() > r_dark.x()
    picked = []
    seg.changed.connect(picked.append)
    QTest.mouseClick(seg, Qt.LeftButton, Qt.NoModifier, r_dark.center().toPoint())
    assert picked == ["dark"] and seg.value == "dark"


def test_hotkey_reads_left_to_right(app):
    from freefall.ui.widgets import Keycap, hotkey_view

    w = hotkey_view("ctrl+alt+space")
    caps = [c.text() for c in w.findChildren(Keycap)]
    assert caps == ["Ctrl", "Alt", "Space"] and w.layoutDirection() == Qt.LeftToRight


def test_onboarding_walkthrough(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from freefall.ui.onboarding import Onboarding

    s = Settings()
    done = []
    ob = Onboarding(s)
    ob.finished.connect(done.append)
    ob.show()
    for _ in range(4):
        ob._next()
    assert ob.index == 4 and ob.next_btn.text() == strings.tr("ob.finish")
    ob._pick_theme("dark")
    assert theme.current().dark
    ob._next()
    assert done and done[0].onboarded and done[0].theme == "dark"
    theme.manager().set_setting("light")


def test_settings_apply_live(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from freefall.ui.settings_dialog import SettingsWindow

    s = Settings()
    w = SettingsWindow(s, ["1 · 1920×1080"])
    changes = []
    w.changed.connect(lambda st, key: changes.append(key))
    w.show()
    w.theme.changed.emit("dark")
    w.theme.set_value("dark")
    w._set("theme", "dark")
    w.pause.setChecked(True)
    assert "theme" in changes and "pause_on_user_input" in changes
    assert s.theme == "dark" and s.pause_on_user_input is True
    theme.manager().set_setting("light")


def test_hebrew_step_descriptions(app):
    from freefall.ui.describe import describe

    assert describe(Action("type", text="שלום")) == "הקלדה: ״שלום״"
    assert describe(Action("key", combo="ctrl+s")) == "מקש ctrl+s"
    # English inside Hebrew keeps its own direction (a Unicode isolate), so the sentence stays in order
    assert describe(Action("element", element_id=3, element_action="set_value", text="x@y.z")) == "מילוי שדה: ״\u2068x@y.z\u2069״"
    assert describe(Action("element", element_id=3, element_action="click", text="Send")) == "לוחץ על ״\u2068Send\u2069״"
    strings.set_language("en")
    try:
        assert describe(Action("click", 1, 2)) == "Click"
    finally:
        strings.set_language("he")


def test_toggle_knob_moves_right_when_on(app):
    from PySide6.QtGui import QImage, QPainter

    from freefall.ui.widgets import Toggle

    def knob_x(on: bool) -> int:
        t = Toggle(on)
        t._pos = 1.0 if on else 0.0
        img = t.grab().toImage()
        # the white knob: rightmost/leftmost bright pixel on the middle row
        y = img.height() // 2
        xs = [x for x in range(img.width()) if img.pixelColor(x, y).lightness() > 245]
        return sum(xs) // len(xs)

    assert knob_x(True) > knob_x(False)


def test_voice_session_shows_only_freefalls_mark(app):
    """Talking: the text pill steps aside; FreeFall floats as its mark with a small
    label and a stop button. The shortcut (focus) brings the pill back."""
    from freefall.ui.overlay import Overlay

    o = Overlay()
    o.show()
    o.set_mic(True)
    assert not o.capsule.isVisibleTo(o) and o.presence.isVisibleTo(o)
    assert o.presence.chip.stop.isVisibleTo(o) and o.title.text() == strings.tr("title.listening")
    stops = []
    o.mic_toggled.connect(stops.append)
    o.presence.chip.stop.click()
    assert stops == [False]  # the small stop ends the voice session
    o.focus_input()
    assert o.capsule.isVisibleTo(o)
    o.close()
