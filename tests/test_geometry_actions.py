import sys
import pytest

from freefall.actions import Action, KeyParseError, normalize_key, parse_combo
from freefall.geometry import FrameGeometry, Rect, resized_size, visual_tokens


def test_resized_size_matches_documented_examples():
    # standard tier example from the vision docs
    assert resized_size(1920, 1080, 1568, 1568) == (1456, 819)
    assert resized_size(1075, 1520, 1568, 1568) == (924, 1307)


def test_resized_size_fits_budget():
    for budget in (1400, 2000, 2700, 4784):
        w, h = resized_size(3840, 2160, 2576, budget)
        assert visual_tokens(w, h) <= budget
        assert abs(w / h - 16 / 9) < 0.01


def test_small_image_unchanged():
    assert resized_size(800, 600, 2576, 4784) == (800, 600)


def test_coordinate_round_trip_on_offset_monitor():
    geo = FrameGeometry(Rect(-1920, 0, 1920, 1080), 1280, 720)
    px, py = geo.to_screen(640, 360)
    assert (px, py) == (-1920 + 960, 540)
    assert geo.to_model(px, py) == (640, 360)
    # clamped to the monitor
    assert geo.to_screen(5000, -10) == (-1, 0)


@pytest.mark.parametrize(
    "combo,expected",
    [
        ("ctrl+s", (["ctrl"], "s")),
        ("Control+Shift+Escape", (["ctrl", "shift"], "escape")),
        ("cmd+c", (["cmd"], "c") if sys.platform == "darwin" else (["ctrl"], "c")),
        ("super", (["cmd"], None) if sys.platform == "darwin" else (["win"], None)),
        ("Return", ([], "enter")),
        ("Page_Down", ([], "pagedown")),
        ("ctrl++", (["ctrl"], "+")),
        (["CTRL", "ALT", "DELETE"], (["ctrl", "alt"], "delete")),
        (["ARROWLEFT"], ([], "left")),
        ("F5", ([], "f5")),
        ("ctrl+minus", (["ctrl"], "-")),
    ],
)
def test_parse_combo(combo, expected):
    assert parse_combo(combo) == expected


def test_parse_combo_rejects_garbage():
    with pytest.raises(KeyParseError):
        parse_combo("ctrl+banana")
    with pytest.raises(KeyParseError):
        parse_combo("a+b")


def test_single_letters_and_hebrew():
    assert normalize_key("A") == "a"
    assert normalize_key("ש") == "ש"


def test_describe():
    assert Action("click", 10, 20).describe() == "Click at (10, 20)"
    assert Action("key", combo="ctrl+s", repeat=2).describe() == "Press ctrl+s ×2"
    assert Action("scroll", 1, 2, scroll_y=3).describe() == "Scroll down 3 at (1, 2)"
