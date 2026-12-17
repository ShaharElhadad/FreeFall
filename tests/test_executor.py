import pytest

from freefall.actions import Action
from freefall.executor import ActionBlocked
from freefall.winutil import ForegroundInfo


def test_click_maps_model_to_physical(executor):
    frame = executor.screenshot()
    assert (frame.width, frame.height) != (2560, 1440)  # scaled for the model
    executor.run(Action("click", frame.width / 2, frame.height / 2))
    moves = [e for e in executor.driver.events if e[0] == "move"]
    x, y = moves[-1][1:]
    assert abs(x - 1280) <= 2 and abs(y - 720) <= 2
    assert ("button", "left", True) in executor.driver.events


def test_modifier_click_and_keys(executor):
    executor.screenshot()
    executor.run(Action("click", 5, 5, modifiers=["ctrl"]))
    ev = executor.driver.events
    i_down = ev.index(("key", "ctrl", True))
    i_click = ev.index(("button", "left", True))
    i_up = ev.index(("key", "ctrl", False))
    assert i_down < i_click < i_up

    executor.driver.events.clear()
    executor.run(Action("key", combo="ctrl+shift+t"))
    assert executor.driver.events == [
        ("key", "ctrl", True), ("key", "shift", True),
        ("key", "t", True), ("key", "t", False),
        ("key", "shift", False), ("key", "ctrl", False),
    ]


def test_type_and_scroll(executor):
    executor.screenshot()
    executor.run(Action("type", text="שלום world"))
    executor.run(Action("scroll", 10, 10, scroll_y=-3))
    assert ("type", "שלום world") in executor.driver.events
    assert ("wheel", -3, 0) in executor.driver.events


def test_drag_interpolates_and_releases(executor):
    executor.screenshot()
    executor.run(Action("drag", path=[(10, 10), (100, 100)]))
    ev = executor.driver.events
    assert ev.count(("button", "left", True)) == 1
    assert [e for e in ev if e[0] == "button"][-1] == ("button", "left", False)
    assert sum(1 for e in ev if e[0] == "move") >= 8


def test_zoom_returns_image(executor):
    executor.screenshot()
    r = executor.run(Action("zoom", region=(0, 0, 100, 50)))
    assert r.ok and r.frame is not None and r.frame.width > 100


def test_blocked_app(executor):
    executor.foreground = lambda: ForegroundInfo(5, "Vault", "keepass.exe")
    executor.screenshot()
    with pytest.raises(ActionBlocked):
        executor.run(Action("click", 1, 1))
    # observing is still fine
    assert executor.run(Action("screenshot")).ok


def test_bad_key_is_reported_not_raised(executor):
    r = executor.run(Action("key", combo="ctrl+banana"))
    assert not r.ok and "unknown key" in r.text


def test_cursor_goes_back_to_the_user(executor):
    """Two mice: the agent borrows the cursor for an action, then returns it."""
    frame = executor.screenshot()
    executor.driver.move(100, 200)  # where the user left their mouse
    held = []
    executor.block_user_mouse = held.append
    executor.run(Action("click", frame.width - 5, frame.height - 5))
    ev = executor.driver.events
    i_press = ev.index(("button", "left", True))
    assert ev[i_press - 1][0] == "move" and ev[i_press - 1][1:] != (100, 200)
    assert executor.driver.cursor_pos() == (100, 200)
    assert held == [True, False]


def test_hover_and_held_button_keep_the_cursor(executor):
    frame = executor.screenshot()
    executor.driver.move(100, 200)
    executor.run(Action("move", 50, 50))
    assert executor.driver.cursor_pos() != (100, 200)  # hovering: stay there
    executor.run(Action("mouse_down"))
    executor.run(Action("move", 60, 60))
    assert executor.driver.cursor_pos() != (100, 200)
    executor.run(Action("mouse_up"))
    assert executor.driver.cursor_pos() == (100, 200)  # released: back to the user


def test_user_moving_meanwhile_becomes_the_new_home(executor):
    executor.screenshot()
    executor.driver.move(100, 200)
    executor.run(Action("move", 50, 50))
    executor.driver.move(300, 300)  # the user moved their mouse in between
    executor.run(Action("click", 20, 20))
    assert executor.driver.cursor_pos() == (300, 300)


def test_return_cursor_can_be_turned_off(executor):
    executor.screenshot()
    executor.return_cursor = False
    executor.driver.move(100, 200)
    executor.run(Action("click", 20, 20))
    assert executor.driver.cursor_pos() != (100, 200)


def test_background_click_leaves_the_users_cursor_alone(executor, monkeypatch):
    """Where the app accepts window messages, the agent clicks without the real cursor."""
    from freefall import winutil

    posted = []
    monkeypatch.setattr(winutil, "window_at", lambda x, y: (77, 70))
    monkeypatch.setattr(winutil, "accepts_background_input", lambda root: root == 70)
    monkeypatch.setattr(winutil, "post_mouse", lambda h, msg, x, y, w=0: posted.append((h, msg)) or True)
    frame = executor.screenshot()
    executor.driver.move(100, 200)
    executor.driver.events.clear()
    executor.run(Action("click", frame.width / 2, frame.height / 2))
    assert [m for _, m in posted] == [winutil.WM_MOUSEMOVE, winutil.WM_LBUTTONDOWN, winutil.WM_LBUTTONUP]
    assert executor.driver.events == [] and executor.driver.cursor_pos() == (100, 200)
    assert executor.target_hwnd == 70 and executor.last_background
    posted.clear()
    executor.run(Action("path", strokes=[[(10, 10), (60, 60)]], closed=[False]))
    assert posted[1][1] == winutil.WM_LBUTTONDOWN and posted[-1][1] == winutil.WM_LBUTTONUP
    assert executor.driver.events == []


def test_apps_without_background_input_use_the_real_cursor(executor, monkeypatch):
    from freefall import winutil

    monkeypatch.setattr(winutil, "window_at", lambda x, y: (5, 5))
    monkeypatch.setattr(winutil, "accepts_background_input", lambda root: False)
    executor.screenshot()
    executor.run(Action("click", 20, 20))
    assert ("button", "left", True) in executor.driver.events and not executor.last_background
