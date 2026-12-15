"""Runs `Action`s against the real desktop."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from . import winutil
from .actions import Action, KeyParseError, parse_combo
from .geometry import MAX_VISUAL_TOKENS, FrameGeometry, catmull_rom, densify
from .screen import Frame, ScreenCapturer
from .speed import SpeedProfile
from .uia import Inspector, format_elements, make_inspector
from .winput import InputDriver


class ActionBlocked(Exception):
    """Raised when an action targets an app the user has blocked."""


@dataclass
class ActionResult:
    ok: bool
    text: str = "OK"
    frame: Optional[Frame] = None  # for screenshot / zoom


class Executor:
    def __init__(
        self,
        driver: InputDriver,
        capturer: ScreenCapturer,
        blocked_apps: list[str] | None = None,
        on_point: Callable[[int, int, str], None] | None = None,
        own_windows: Callable[[], list[int]] | None = None,
        foreground: Callable[[], winutil.ForegroundInfo] = winutil.foreground,
        inspector: Optional[Inspector] = None,
    ):
        self.driver = driver
        self.capturer = capturer
        self.blocked = {a.lower() for a in (blocked_apps or [])}
        self.on_point = on_point or (lambda x, y, kind: None)
        self.own_windows = own_windows or (lambda: [])
        self.foreground = foreground
        self.geometry: Optional[FrameGeometry] = None
        self.speed: Optional[SpeedProfile] = None
        # Full-resolution screenshots while drawing or reading fine detail.
        self.precise = False
        # Checked between strokes / chunks; True means stop as soon as possible.
        self.should_abort: Callable[[], bool] = lambda: False
        self._inspector = inspector
        self.ui_enabled = True
        self.last_ui_s = 0.0

    # -- screenshots ---------------------------------------------------------

    def screenshot(self) -> Frame:
        assert self.speed is not None
        if self.precise:
            frame = self.capturer.frame(MAX_VISUAL_TOKENS, max(self.speed.jpeg_quality, 90))
        else:
            frame = self.capturer.frame(self.speed.max_visual_tokens, self.speed.jpeg_quality)
        self.geometry = frame.geometry
        return frame

    # -- UI Automation ---------------------------------------------------------

    @property
    def inspector(self) -> Inspector:
        if self._inspector is None:
            self._inspector = make_inspector()
        return self._inspector

    @property
    def ui_available(self) -> bool:
        return self.ui_enabled and self.inspector.available

    def ui_snapshot(self, query: str = "", limit: int = 120) -> str:
        """List the active window's elements in screenshot coordinates ("" if unavailable)."""
        if not self.ui_available:
            return ""
        fg = self.foreground()
        if not fg.hwnd:
            return ""
        if fg.process and fg.process in self.blocked:
            return f"(UI elements of {fg.process} are hidden: the user blocked this app.)"
        geo = self._geo()
        m = geo.monitor
        t0 = time.perf_counter()
        elements = self.inspector.snapshot(fg.hwnd, query=query, bounds=(m.left, m.top, m.right, m.bottom))
        self.last_ui_s = time.perf_counter() - t0
        if not elements:
            return f"(No {'matching ' if query else ''}UI elements found in {fg.describe()}.)"
        return format_elements(elements, geo.to_model, limit=limit,
                               header=f"UI elements in {fg.describe()} (use ids with element_action):")

    def _geo(self) -> FrameGeometry:
        if self.geometry is None:
            self.screenshot()
        assert self.geometry is not None
        return self.geometry

    # -- safety --------------------------------------------------------------

    def check_target(self) -> None:
        fg = self.foreground()
        if fg.process and fg.process in self.blocked:
            raise ActionBlocked(
                f"The user has blocked Freefall from operating {fg.process}. "
                "Do not interact with this app; tell the user to do this part themselves."
            )

    # -- execution -----------------------------------------------------------

    def _point(self, a: Action) -> tuple[int, int]:
        if a.has_point:
            return self._geo().to_screen(a.x, a.y)
        return self.driver.cursor_pos()

    def _with_mods(self, mods: list[str], fn: Callable[[], None]) -> None:
        for m in mods:
            self.driver.key(m, True)
        try:
            fn()
        finally:
            for m in reversed(mods):
                self.driver.key(m, False)

    def run(self, a: Action) -> ActionResult:
        d = self.driver
        k = a.kind

        if k == "screenshot":
            return ActionResult(True, "Screenshot taken.", self.screenshot())
        if k == "zoom":
            if not a.region or len(a.region) != 4:
                return ActionResult(False, "zoom needs region [x0, y0, x1, y1].")
            assert self.speed is not None
            frame = self.capturer.zoom(self._geo(), a.region, self.speed.max_visual_tokens)
            return ActionResult(True, "Zoomed region (coordinates still refer to the full screenshot).", frame)
        if k == "cursor_position":
            x, y = self._geo().to_model(*d.cursor_pos())
            return ActionResult(True, f"Cursor is at ({x}, {y}).")
        if k == "wait":
            time.sleep(min(max(a.duration, 0.0), 30.0))
            return ActionResult(True)
        if k == "ui_list":
            if not self.ui_available:
                return ActionResult(False, "UI Automation is not available here; use the screenshot and zoom.")
            return ActionResult(True, self.ui_snapshot(query=a.text or "", limit=200))

        self.check_target()

        if k in ("click", "double_click", "triple_click", "move", "mouse_down", "mouse_up", "scroll"):
            px, py = self._point(a)
            self.on_point(px, py, k)
            with winutil.pass_clicks_through(self.own_windows(), px, py):
                if a.has_point:
                    d.move(px, py)
                    if k != "move":
                        time.sleep(0.015)  # let hover state settle before the click
                if k == "move":
                    pass
                elif k == "mouse_down":
                    d.button(a.button, True)
                elif k == "mouse_up":
                    d.button(a.button, False)
                elif k == "scroll":
                    self._with_mods(a.modifiers, lambda: d.wheel(a.scroll_y, a.scroll_x))
                else:
                    count = {"click": 1, "double_click": 2, "triple_click": 3}[k]
                    self._with_mods(a.modifiers, lambda: d.click(a.button, count))
            return ActionResult(True)

        if k == "drag":
            if len(a.path) < 2:
                return ActionResult(False, "drag needs at least two points.")
            geo = self._geo()
            pts = [geo.to_screen(x, y) for x, y in a.path]
            self.on_point(*pts[0], "drag")

            def do_drag():
                d.move(*pts[0])
                d.button("left", True)
                try:
                    time.sleep(0.05)
                    prev = pts[0]
                    for nxt in pts[1:]:
                        steps = 8
                        for i in range(1, steps + 1):
                            d.move(
                                prev[0] + (nxt[0] - prev[0]) * i // steps,
                                prev[1] + (nxt[1] - prev[1]) * i // steps,
                            )
                            time.sleep(0.01)
                        prev = nxt
                    time.sleep(0.05)
                finally:
                    d.button("left", False)
                self.on_point(*pts[-1], "drop")

            with winutil.pass_clicks_through(self.own_windows(), *pts[0]):
                self._with_mods(a.modifiers, do_drag)
            return ActionResult(True)

        if k in ("key", "hold_key"):
            try:
                mods, key = parse_combo(a.combo or "")
            except KeyParseError as e:
                return ActionResult(False, str(e))
            if k == "key":
                d.press_combo(mods, key, min(max(a.repeat, 1), 100))
            else:
                held = mods + ([key] if key else [])
                for h in held:
                    d.key(h, True)
                try:
                    time.sleep(min(max(a.duration, 0.0), 10.0))
                finally:
                    for h in reversed(held):
                        d.key(h, False)
            return ActionResult(True)

        if k == "type":
            assert self.speed is not None
            d.type_text(a.text or "", self.speed.type_chunk_delay)
            return ActionResult(True)

        if k == "path":
            return self._draw(a)

        if k == "element":
            return self._element(a)

        if k == "paste":
            return self._paste(a.text or "")

        return ActionResult(False, f"Unsupported action: {k}")

    # -- drawing ---------------------------------------------------------------

    def _draw(self, a: Action) -> ActionResult:
        d = self.driver
        geo = self._geo()
        screen_strokes: list[list[tuple[int, int]]] = []
        for i, pts in enumerate(a.strokes):
            closed = a.closed[i] if i < len(a.closed) else False
            if a.smooth:
                pts = catmull_rom(pts, closed=closed, spacing=3.0)
            elif closed:
                pts = list(pts) + [pts[0]]
            screen = [geo.to_screen(x, y) for x, y in pts]
            screen_strokes.append(densify(screen, max_step=4.0))
        if not screen_strokes:
            return ActionResult(False, "Nothing to draw.")
        self.on_point(*screen_strokes[0][0], "draw")
        drawn = 0
        with winutil.pass_clicks_through(self.own_windows(), *screen_strokes[0][0]):
            for m in a.modifiers:
                d.key(m, True)
            try:
                for stroke in screen_strokes:
                    if self.should_abort():
                        break
                    d.move(*stroke[0])
                    time.sleep(0.012)
                    d.button("left", True)
                    try:
                        time.sleep(0.012)
                        for j, p in enumerate(stroke[1:], 1):
                            d.move(*p)
                            if j % 3 == 0:
                                time.sleep(0.002)  # let the app sample the movement
                        time.sleep(0.012)
                    finally:
                        d.button("left", False)  # never leave the button held
                    drawn += 1
            finally:
                for m in reversed(a.modifiers):
                    d.key(m, False)
        if drawn < len(screen_strokes):
            return ActionResult(False, f"Stopped after {drawn} of {len(screen_strokes)} strokes.")
        return ActionResult(True, f"Drew {drawn} stroke{'s' if drawn != 1 else ''}.")

    # -- clipboard -------------------------------------------------------------

    def _paste(self, text: str) -> ActionResult:
        d = self.driver
        try:
            previous = d.clipboard_get()
        except Exception:
            previous = None
        try:
            d.clipboard_set(text)
        except Exception as e:
            return ActionResult(False, f"Could not use the clipboard ({e}); type the text instead.")
        d.press_combo(["ctrl"], "v")
        time.sleep(0.3)  # the target app reads the clipboard asynchronously
        if previous is not None:
            try:
                d.clipboard_set(previous)
            except Exception:
                pass
        return ActionResult(True, f"Pasted {len(text)} characters.")

    # -- elements --------------------------------------------------------------

    def _element(self, a: Action) -> ActionResult:
        if not self.ui_available:
            return ActionResult(False, "UI Automation is not available here; use pixel coordinates.")
        insp = self.inspector
        assert a.element_id is not None
        try:
            if a.element_action in ("click", "double_click", "right_click"):
                l, t, r, b = insp.current_rect(a.element_id)
                if r - l < 1 or b - t < 1:
                    return ActionResult(False, f"Element #{a.element_id} is not visible.")
                px, py = (l + r) // 2, (t + b) // 2
                self.on_point(px, py, "click")
                button = "right" if a.element_action == "right_click" else "left"
                count = 2 if a.element_action == "double_click" else 1
                with winutil.pass_clicks_through(self.own_windows(), px, py):
                    self.driver.move(px, py)
                    time.sleep(0.015)
                    self.driver.click(button, count)
                el = insp.get(a.element_id)
                return ActionResult(True, f'Clicked #{a.element_id} {el.role} "{el.name[:40]}".')
            el = insp.get(a.element_id)
            cx, cy = el.center
            self.on_point(cx, cy, "click")
            return ActionResult(True, insp.act(a.element_id, a.element_action, a.text))
        except (KeyError, RuntimeError) as e:
            return ActionResult(False, str(e).strip("'\""))
