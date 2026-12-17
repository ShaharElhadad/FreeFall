"""On-screen marks (show_on_screen) and the mouse speed."""

import time

import pytest

from freefall.actions import Action
from freefall.agent.base import custom_tool_to_action


def test_show_tool_validates():
    a = custom_tool_to_action("show_on_screen", {"text": "Quick Selection is here", "arrow": [[300, 120], [90, 200]],
                                                  "circle": [70, 180, 110, 220], "color": "#22C55E"})
    kinds = [m["kind"] for m in a.marks]
    assert a.kind == "annotate" and kinds == ["circle", "arrow", "text"]
    assert custom_tool_to_action("show_on_screen", {"clear": True}).clear
    with pytest.raises(ValueError):
        custom_tool_to_action("show_on_screen", {})
    with pytest.raises(ValueError):
        custom_tool_to_action("show_on_screen", {"text": "x", "color": "green"})


def test_marks_reach_the_overlay_in_screen_pixels(executor):
    shown = []
    executor.on_annotate = lambda marks, clear: shown.append((marks, clear))
    frame = executor.screenshot()
    a = custom_tool_to_action("show_on_screen", {"text": "Here", "at": [frame.width / 2, frame.height / 2],
                                                  "arrow": [[0, 0], [frame.width, frame.height]]})
    r = executor.run(a)
    assert r.ok and "Shown" in r.text
    marks, clear = shown[0]
    text = next(m for m in marks if m["kind"] == "text")
    arrow = next(m for m in marks if m["kind"] == "arrow")
    assert abs(text["at"][0] - 1280) <= 3 and abs(text["at"][1] - 720) <= 3  # 2560x1440 screen
    assert arrow["points"][-1][0] >= 2550
    assert executor.driver.events == []  # showing never clicks


def test_mouse_speed_glides_before_acting(executor):
    executor.screenshot()
    executor.travel_s = 0.2
    t0 = time.perf_counter()
    executor.run(Action("click", 10, 10))
    assert time.perf_counter() - t0 >= 0.2
    executor.travel_s = 0.0
    t0 = time.perf_counter()
    executor.run(Action("click", 10, 10))
    assert time.perf_counter() - t0 < 0.2


def test_overlay_draws_marks(executor):
    from PySide6.QtWidgets import QApplication

    from freefall.geometry import Rect
    from freefall.ui.glow import ScreenGlow

    app = QApplication.instance() or QApplication([])
    g = ScreenGlow()
    g.resize(1280, 720)
    g._phys, g._dpr = Rect(0, 0, 1280, 720), 1.0
    g.annotate([{"kind": "text", "text": "Hi", "at": (100, 100)}, {"kind": "circle", "box": (10, 10, 50, 50)}])
    assert len(g.marks) == 2
    g.grab()  # paints without errors
    g.annotate([], clear=True)
    assert g.marks == []
    g.close()
