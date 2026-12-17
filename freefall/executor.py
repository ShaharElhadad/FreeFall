"""Runs `Action`s against the real desktop."""

from __future__ import annotations

import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Optional

from . import winutil
from .actions import Action, KeyParseError, parse_combo
from .geometry import MAX_VISUAL_TOKENS, FrameGeometry, catmull_rom, densify
from .screen import Frame, ScreenCapturer
from .speed import SpeedProfile
from .uia import Inspector, format_elements, make_inspector
from .winput import InputDriver

# Terminals: typed text stays typed (Ctrl+V may mean something else there).
TERMINALS = {"windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "openconsole.exe",
             "wezterm-gui.exe", "alacritty.exe", "putty.exe", "mintty.exe", "wsl.exe", "bash.exe", "kitty.exe"}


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
        # Shapes traced or drawn this conversation, by id (trace_shape / draw_shape).
        self.shapes: dict = {}
        self._next_shape = 1
        # Files the user attached to the conversation, in order ("attachment 1" = first).
        self.attachments: list[str] = []
        # "Two mice": after each pointer action the cursor goes back to where the
        # user left it; the agent's pointer is drawn on screen (on_point). During
        # the action the user's physical mouse is held off (block_user_mouse).
        self.return_cursor = True
        self.block_user_mouse: Callable[[bool], None] = lambda on: None
        self._home: Optional[tuple[int, int]] = None  # the user's cursor position
        self._agent_at: Optional[tuple[int, int]] = None  # where the agent left the cursor
        self._held = False  # the agent holds a mouse button between actions
        # Background input: click, drag and draw by sending mouse messages straight
        # to the target window, so the user's cursor never moves (apps that allow it).
        self.background_pointer = True
        # On-screen marks (show_on_screen) go to the overlay: (marks in physical pixels, clear).
        self.on_annotate: Callable[[list, bool], None] = lambda marks, clear: None
        # Mouse speed: the drawn pointer glides this long to each point before acting.
        self.travel_s = 0.0
        self.typing_style = "type"  # in desktop apps on Windows: "type" (letter by letter, checked) or "paste"
        self.target_hwnd = 0  # the top-level window the agent works in
        self.last_background = False  # whether the latest pointer action went in the background

    @contextmanager
    def _pointer(self, *points, keep_cursor: bool = False):
        """Run a mouse action: through our windows, with the user's mouse held
        off, and the cursor returned to the user afterwards (unless the agent
        still needs it there: hovering or a held button)."""
        d = self.driver
        if points:
            root = winutil.window_at(*points[0])[1]
            if root and root not in self.own_windows():
                self.target_hwnd = root
        cur = d.cursor_pos()
        if self._home is None or cur != self._agent_at:
            self._home = cur  # the cursor is where the user put it
        self.block_user_mouse(True)
        try:
            with winutil.pass_clicks_through(self.own_windows(), *points):
                yield
        finally:
            if self.return_cursor and not keep_cursor and not self._held and self._home is not None:
                time.sleep(0.03)  # let the app take the click at the agent's position first
                d.move(*self._home)
                self._home = self._agent_at = None
            else:
                self._agent_at = d.cursor_pos()
            self.block_user_mouse(False)

    def _background_target(self, px: int, py: int) -> int:
        """The window to post mouse messages to at (px, py), or 0 to use the real cursor."""
        if not self.background_pointer or self._held:
            return 0
        child, root = winutil.window_at(px, py)
        if not child or root in self.own_windows() or not winutil.accepts_background_input(root):
            return 0
        self.target_hwnd = root
        return child

    def _post_click(self, hwnd: int, px: int, py: int, button: str, count: int) -> None:
        W = winutil
        down, up, mk = ((W.WM_RBUTTONDOWN, W.WM_RBUTTONUP, W.MK_RBUTTON) if button == "right"
                        else (W.WM_LBUTTONDOWN, W.WM_LBUTTONUP, W.MK_LBUTTON))
        W.post_mouse(hwnd, W.WM_MOUSEMOVE, px, py, 0)
        time.sleep(0.01)
        for i in range(count):
            msg = W.WM_LBUTTONDBLCLK if (i == 1 and button == "left") else down
            W.post_mouse(hwnd, msg, px, py, mk)
            W.post_mouse(hwnd, up, px, py, 0)
            time.sleep(0.01)
        time.sleep(0.03)  # let the app handle them before the next action

    def _post_stroke(self, hwnd: int, pts: list[tuple[int, int]]) -> None:
        W = winutil
        W.post_mouse(hwnd, W.WM_MOUSEMOVE, *pts[0], 0)
        W.post_mouse(hwnd, W.WM_LBUTTONDOWN, *pts[0], W.MK_LBUTTON)
        time.sleep(0.012)
        for j, p in enumerate(pts[1:], 1):
            W.post_mouse(hwnd, W.WM_MOUSEMOVE, *p, W.MK_LBUTTON)
            if j % 3 == 0:
                time.sleep(0.002)  # let the app sample the movement
        W.post_mouse(hwnd, W.WM_LBUTTONUP, *pts[-1], 0)
        time.sleep(0.012)

    @contextmanager
    def _keyboard_focus(self):
        """Keys go to the active window. If the user has moved to another window
        while the agent works, the agent's window gets the keys for this moment
        (the user's keyboard held off), then the user's window is active again."""
        fg = self.foreground().hwnd
        target = self.target_hwnd
        if not target or not fg or fg == target or target in self.own_windows():
            yield
            return
        self.block_user_mouse(True)
        try:
            winutil.activate(target)
            time.sleep(0.05)
            yield
        finally:
            time.sleep(0.03)
            winutil.activate(fg)
            self.block_user_mouse(False)

    def release_pointer(self) -> None:
        """End of a task: give the cursor back if the agent still had it."""
        if self._home is not None and self.return_cursor and not self._held:
            try:
                if self.driver.cursor_pos() == self._agent_at:
                    self.driver.move(*self._home)
            except Exception:
                pass
        self._home = self._agent_at = None
        self._held = False
        self.target_hwnd = 0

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

    def ui_snapshot(self, query: str = "", limit: int = 120, include_text: bool = False) -> str:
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
        elements = self.inspector.snapshot(fg.hwnd, query=query, include_text=include_text,
                                           bounds=(m.left, m.top, m.right, m.bottom))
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
                f"The user has blocked FreeFall from operating {fg.process}. "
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
        if k == "read_page":
            return self._read_page(a.detail or "interactive", a.text or "")
        if k == "annotate":
            return self._annotate(a)

        self.check_target()

        if k in ("click", "double_click", "triple_click", "move", "mouse_down", "mouse_up", "scroll"):
            px, py = self._point(a)
            self._glide(px, py, k)
            if k == "mouse_down":
                self._held = True
            elif k == "mouse_up":
                self._held = False
            if k in ("click", "double_click", "triple_click") and not a.modifiers and a.has_point:
                with winutil.pass_clicks_through(self.own_windows(), (px, py)):
                    target = self._background_target(px, py)
                    if target:
                        count = {"click": 1, "double_click": 2, "triple_click": 3}[k]
                        self._post_click(target, px, py, a.button, count)
                        self.last_background = True
                        return ActionResult(True)
            self.last_background = False
            with self._pointer((px, py), keep_cursor=k in ("move", "mouse_down")):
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
            self._glide(*pts[0], "drag")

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

            if not a.modifiers:
                with winutil.pass_clicks_through(self.own_windows(), pts[0]):
                    target = self._background_target(*pts[0])
                    if target:
                        dense = densify(pts, max_step=6.0)
                        self._post_stroke(target, dense)
                        self.on_point(*pts[-1], "drop")
                        return ActionResult(True)
            with self._pointer(pts[0], pts[-1]):
                self._with_mods(a.modifiers, do_drag)
            return ActionResult(True)

        if k in ("key", "hold_key"):
            combo = (a.combo or "").strip()
            try:
                if k == "key" and len(combo.split()) > 1:
                    # "ctrl+a Delete": several combos pressed one after another
                    seq = [parse_combo(c) for c in combo.split()]
                else:
                    seq = [parse_combo(combo)]
            except KeyParseError as e:
                return ActionResult(False, f"{e}. Key names: enter, escape, tab, backspace, delete, "
                                           "space, up/down/left/right, home, end, pageup, pagedown, f1-f24, "
                                           "win, ctrl, alt, shift, or a single character; combine with +.")
            mods, key = seq[0]
            with self._keyboard_focus():
                return self._press(a, k, seq, mods, key)

        if k == "type":
            assert self.speed is not None
            text = a.text or ""
            if self._desktop_app_typing(text):
                with self._keyboard_focus():
                    # Only a text field or document can be checked (or pasted into). Anything else
                    # (a list that picks an item as you type its name) gets plain typing, as before.
                    reader = self.inspector.focused_text() if self.ui_available else None
                    if reader is not None and self.typing_style == "paste":
                        r = self._paste(text)
                        return ActionResult(r.ok, "Typed." if r.ok else r.text)
                    if reader is not None:
                        # Letter by letter, each checked. Characters outside the basic plane (emoji)
                        # are pasted: Notepad drops the first UTF-16 half of a typed emoji.
                        run = ""
                        for ch in text + "\0":
                            if ch != "\0" and ord(ch) <= 0xFFFF:
                                run += ch
                                continue
                            if run:
                                d.type_text(run, 0.0, settle=self._settle_on(reader))
                                run = ""
                            if ch != "\0":
                                self._paste(ch, settle=self._settle_on(reader))
                        return ActionResult(True)
            with self._keyboard_focus():
                d.type_text(text, self.speed.type_chunk_delay)
            return ActionResult(True)

        if k == "path":
            return self._draw(a)

        if k == "element":
            return self._element(a)

        if k == "paste":
            with self._keyboard_focus():
                return self._paste(a.text or "")

        return self._more(a)

    def _press(self, a: Action, k: str, seq, mods, key) -> ActionResult:
        d = self.driver
        if k == "key":
            for _ in range(min(max(a.repeat, 1), 100)):
                for m, kk in seq:
                    d.press_combo(m, kk, 1)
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

    def _more(self, a: Action) -> ActionResult:
        k = a.kind
        if k == "trace":
            return self._trace(a)
        if k == "navigate":
            with self._keyboard_focus():
                return self._navigate(a.text or "", new_tab=a.element_action == "new_tab")
        if k == "shape":
            return self._draw_shape(a)
        return ActionResult(False, f"Unsupported action: {k}")

    def _annotate(self, a: Action) -> ActionResult:
        geo = self._geo()
        out = []
        for m in a.marks:
            m = dict(m)
            if "at" in m:
                m["at"] = geo.to_screen(*m["at"])
            if "points" in m:
                m["points"] = [geo.to_screen(*pt) for pt in m["points"]]
            if "box" in m:
                x0, y0 = geo.to_screen(m["box"][0], m["box"][1])
                x1, y1 = geo.to_screen(m["box"][2], m["box"][3])
                m["box"] = (x0, y0, x1, y1)
            out.append(m)
        self.on_annotate(out, a.clear)
        return ActionResult(True, "Shown on the screen." if out else "Cleared the screen.")

    def _glide(self, px: int, py: int, kind: str) -> None:
        """Show the agent's pointer at (px, py); at a slower mouse speed it glides there first."""
        self.on_point(px, py, kind)
        if self.travel_s > 0:
            time.sleep(self.travel_s)

    # -- web pages -------------------------------------------------------------------

    def page_snapshot(self, mode: str = "interactive", query: str = "", limit_chars: int = 12000) -> str:
        """The active window's page (browser) as text with element ids ("" if none)."""
        if not self.ui_available:
            return ""
        fg = self.foreground()
        if not fg.hwnd or (fg.process and fg.process in self.blocked):
            return ""
        t0 = time.perf_counter()
        text = self.inspector.read_page(fg.hwnd, mode=mode, query=query, limit_chars=limit_chars)
        self.last_ui_s = time.perf_counter() - t0
        return text

    def _read_page(self, mode: str, query: str) -> ActionResult:
        if not self.ui_available:
            return ActionResult(False, "Reading pages needs Windows UI Automation, which is not available here.")
        text = self.page_snapshot(mode, query)
        if not text:
            return ActionResult(False, "No page found in the active window. Use ui_elements or a screenshot.")
        if mode != "text":
            text += "\n(Use element_action with these ids; elements marked (below) are scrolled to automatically.)"
        return ActionResult(True, text)

    def _navigate(self, url: str, new_tab: bool = False) -> ActionResult:
        """Open a URL in the active browser tab (or a new tab of the same window): address bar,
        paste, Enter, wait for the page."""
        from .uia import is_browser

        fg = self.foreground()
        if not is_browser(fg.process):
            return ActionResult(False, f"The active window is not a browser ({fg.describe()}). Open or switch to one first.")
        before = self.inspector.page_info(fg.hwnd)[1] if self.ui_available else ""
        d = self.driver
        if new_tab:
            d.press_combo(["cmd" if sys.platform == "darwin" else "ctrl"], "t", 1)  # the address bar has focus
            time.sleep(0.25)
            before = ""
        else:
            d.press_combo(["ctrl"], "l", 1)
        time.sleep(0.08)
        r = self._paste(url)
        if not r.ok:
            d.type_text(url, 0.0)
        d.press_combo([], "enter", 1)
        title, now = "", ""
        if self.ui_available:
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline and not self.should_abort():
                time.sleep(0.25)
                title, now = self.inspector.page_info(fg.hwnd)
                if now and now != before:
                    break
        return ActionResult(True, f'Opened {now or url}' + (f' "{title}"' if title else "")
                            + ". Use read_page to read it.")

    # -- shapes ------------------------------------------------------------------

    def resolve_file(self, ref: str) -> str:
        import os
        import re

        m = re.fullmatch(r"\s*(?:attachment|file|קובץ)?\s*#?(\d+)\s*", ref, re.IGNORECASE)
        if m:
            i = int(m.group(1))
            if not 1 <= i <= len(self.attachments):
                raise ValueError(f"there is no attachment {i} (the user attached {len(self.attachments)})")
            return self.attachments[i - 1]
        path = os.path.expandvars(os.path.expanduser(ref.strip().strip('"')))
        if not os.path.isfile(path):
            raise ValueError(f"file not found: {ref}")
        return path

    def _store_shape(self, shape) -> int:
        sid = self._next_shape
        self._next_shape += 1
        self.shapes[sid] = shape
        return sid

    def _trace(self, a: Action) -> ActionResult:
        from PIL import Image

        from . import shapes

        try:
            if a.file:
                path = self.resolve_file(a.file)
                if path.lower().endswith(".svg"):
                    with open(path, encoding="utf-8", errors="replace") as f:
                        shape = shapes.from_svg(f.read())
                else:
                    with Image.open(path) as im:
                        im.load()
                        shape = shapes.trace_image(im.copy(), a.detail)
                where = path
            else:
                assert a.region is not None
                target = self._geo().region_to_screen(*a.region)
                img, _ = self.capturer.grab(target)
                shape = shapes.trace_image(img, a.detail)
                where = "the screen"
        except (ValueError, OSError) as e:
            return ActionResult(False, f"Could not trace: {e}")
        sid = self._store_shape(shape)
        return ActionResult(True, f"Shape {sid} traced from {where}: {shape.describe()}. "
                                  f"Draw it with draw_shape shape={sid} in a box of that width/height ratio.")

    def _draw_shape(self, a: Action) -> ActionResult:
        from . import shapes

        if a.shape_id is not None:
            shape = self.shapes.get(a.shape_id)
            if shape is None:
                return ActionResult(False, f"No shape {a.shape_id}; trace it again.")
            sid = a.shape_id
        else:
            try:
                shape = shapes.from_svg(a.svg or "")
            except ValueError as e:
                return ActionResult(False, f"Could not read the SVG: {e}")
            sid = self._store_shape(shape)
        assert a.box is not None
        strokes = shapes.fit(shape, a.box, a.keep_aspect)
        res = self._draw(Action("path", strokes=strokes, closed=[False] * len(strokes), modifiers=a.modifiers))
        if res.ok:
            res.text = f"Drew shape {sid}: {len(strokes)} strokes. Zoom in to compare it with the source."
        return res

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
        ends = [st[0] for st in screen_strokes] + [st[-1] for st in screen_strokes]
        if not a.modifiers:
            with winutil.pass_clicks_through(self.own_windows(), screen_strokes[0][0]):
                target = self._background_target(*screen_strokes[0][0])
                if target:
                    drawn = 0
                    for stroke in screen_strokes:
                        if self.should_abort():
                            break
                        self._post_stroke(target, stroke)
                        drawn += 1
                    if drawn < len(screen_strokes):
                        return ActionResult(False, f"Stopped after {drawn} of {len(screen_strokes)} strokes.")
                    return ActionResult(True, f"Drew {drawn} stroke{'s' if drawn != 1 else ''}.")
        with self._pointer(*ends):
            for m in a.modifiers:
                d.key(m, True)
            try:
                for stroke in screen_strokes:
                    if self.should_abort():
                        break
                    self.block_user_mouse(True)  # renew the hold for long drawings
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

    @staticmethod
    def _settle_on(reader, timeout: float = 0.4):
        """After each key: wait until the text's length changes (the character arrived)."""
        state = {"n": reader()}

        def settle() -> bool:
            """True once the character is in the text; False if it did not arrive in time."""
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                n = reader()
                if n != state["n"]:
                    state["n"] = n
                    return True
                time.sleep(0.002)
            return False
        return settle

    def _desktop_app_typing(self, text: str) -> bool:
        """On Windows, typing into a desktop app is checked letter by letter (or pasted).
        Apps that take typed keys asynchronously (Windows 11 Notepad) read them late, with the
        wrong Shift state and Unicode packets all turned into the last character, so typed text
        came out as "The ggggg ggggg ggg". Browsers take typed keys well, and in a terminal
        Ctrl+V can mean something else: they keep plain typing."""
        if sys.platform != "win32" or len(text) < 2 or type(self.driver).__name__ != "WindowsInputDriver":
            return False
        from .uia import is_browser

        process = (self.foreground().process or "").lower()
        return bool(process) and not is_browser(process) and process not in TERMINALS

    def _paste(self, text: str, settle=None) -> ActionResult:
        d = self.driver
        try:
            previous = d.clipboard_get()
        except Exception:
            previous = None
        try:
            d.clipboard_set(text)
        except Exception as e:
            return ActionResult(False, f"Could not use the clipboard ({e}); type the text instead.")
        if settle is not None:
            # hold Ctrl+V until the text is in: Windows 11 Notepad reads Ctrl late, and typed "v"
            d.key("ctrl", True)
            d.key("v", True)
            settle()
            d.key("v", False)
            d.key("ctrl", False)
            time.sleep(0.05)
        else:
            d.press_combo(["ctrl"], "v")
            time.sleep(0.5)  # the target app reads the clipboard asynchronously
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
                m = self._geo().monitor
                if b <= m.top or t >= m.bottom or r <= m.left or l >= m.right:
                    try:  # off screen (further down the page): bring it into view first
                        insp.act(a.element_id, "scroll_into_view")
                        time.sleep(0.15)
                        l, t, r, b = insp.current_rect(a.element_id)
                    except Exception:
                        pass
                if r - l < 1 or b - t < 1:
                    return ActionResult(False, f"Element #{a.element_id} is not visible.")
                px, py = (l + r) // 2, (t + b) // 2
                self._glide(px, py, "click")
                button = "right" if a.element_action == "right_click" else "left"
                count = 2 if a.element_action == "double_click" else 1
                with self._pointer((px, py)):
                    self.driver.move(px, py)
                    time.sleep(0.015)
                    self.driver.click(button, count)
                el = insp.get(a.element_id)
                return ActionResult(True, f'Clicked #{a.element_id} {el.role} "{el.name[:40]}".')
            el = insp.get(a.element_id)
            cx, cy = el.center
            # the agent's own pointer goes there too, even though the app is driven directly
            self._glide(cx, cy, "type" if a.element_action == "set_value" else "click")
            return ActionResult(True, insp.act(a.element_id, a.element_action, a.text))
        except (KeyError, RuntimeError) as e:
            return ActionResult(False, str(e).strip("'\""))
