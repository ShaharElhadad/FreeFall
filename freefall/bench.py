"""`freefall --benchmark`: measure speed and accuracy on fixed, offline tasks.

A benchmark window shows these tasks, one at a time:
  draw    - copy a shape from the left square into the empty square on the right
  type    - type a given paragraph (Hebrew + English) into a text box
  click   - click eight numbered targets in order
  form    - fill a nine-field form (text, dropdown, radio, checkbox, notes) and submit
  table   - sort a table by price, highest first, and enter the column total
  windows - copy codes from a second window into the main one

Everything happens inside FreeFall's own window, so results are reproducible
and need nothing but an API key. Each run reports wall time, steps, model time,
time to first token, execution time, tokens, and an accuracy score, and saves
a JSON report under %APPDATA%\\FreeFall\\benchmarks.

`--scripted` replaces the model with a perfect scripted player. It needs no API
key; CI uses it to check the harness and the input layer on real Windows.
"""

from __future__ import annotations

import difflib
import json
import math
import random
import sys
import time
from dataclasses import dataclass, field
from typing import Optional

from PIL import Image, ImageChops, ImageDraw, ImageFilter
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import winutil
from .agent.base import (
    Backend,
    CallResult,
    StepResult,
    ToolCall,
    current_os,
    custom_tool_to_action,
    system_prompt,
)
from .actions import Action
from .config import Settings, app_dir, get_api_key
from .executor import Executor
from .screen import ScreenCapturer
from .session import Session, SessionEvents
from .winput import default_driver

TASKS = ("draw", "type", "click", "form", "table", "windows")

PARAGRAPH = (
    "FreeFall benchmark, line one: the quick brown fox checks 42 boxes.\n"
    "שורה שנייה: בדיקת הקלדה בעברית, עם מספרים 2026 וסימני פיסוק!"
)

PROMPTS = {
    "draw": (
        "In the 'FreeFall Benchmark' window, copy the black drawing shown in the left square "
        "into the empty white square on the right, as accurately as you can: same shapes, same "
        "size and the same position within the square. Draw with the mouse. Reply 'done' when finished."
    ),
    "type": (
        "In the 'FreeFall Benchmark' window, enter the text shown above the text box into the "
        "text box, exactly as written (two lines). Reply 'done' when finished."
    ),
    "click": (
        "In the 'FreeFall Benchmark' window, click the numbered circles in order from 1 to 8, "
        "once each. Reply 'done' when finished."
    ),
    "form": (
        "In the 'FreeFall Benchmark' window, fill in the registration form with the details shown "
        "in the 'Customer details' card, exactly as written, then click Submit. Reply 'done' when finished."
    ),
    "table": (
        "In the 'FreeFall Benchmark' window, sort the table by Price from highest to lowest, then "
        "type the sum of the Qty column into the 'Total quantity' field and press Enter. "
        "Reply 'done' when finished."
    ),
    "windows": (
        "Copy the five codes shown in the 'FreeFall Codes' window into the text box in the "
        "'FreeFall Benchmark' window, one per line in the same order, then click Done. "
        "Reply 'done' when finished."
    ),
}

FORM_DATA = {
    "Full name": "נועה לוי",
    "Email": "noa.levi@example.com",
    "Phone": "050-555-0142",
    "City": "Haifa",
    "Country": "Israel",
    "Plan": "Pro",
    "Newsletter": "Yes",
    "Start date": "2027-01-15",
    "Notes": "Call after 16:00 and ask for the blue model.",
}
COUNTRIES = ["Choose…", "Canada", "France", "Germany", "Israel", "Japan", "Spain"]
PLANS = ["Basic", "Pro", "Team"]


def table_rows(seed: int = 11) -> list[tuple[str, int, float]]:
    rng = random.Random(seed)
    names = ["Lamp", "Kettle", "Notebook", "Cable", "Mug", "Chair", "Plant pot",
             "Stapler", "Headset", "Backpack", "Clock", "Scarf"]
    prices = rng.sample(range(500, 9999), len(names))
    return [(n, rng.randint(1, 20), p / 100) for n, p in zip(names, prices)]


def window_codes(seed: int = 5) -> list[str]:
    rng = random.Random(seed)
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    return [f"{rng.choice(letters)}{rng.choice(letters)}-{rng.randint(1000, 9999)}" for _ in range(5)]

DRAW_SIZE = 460  # logical pixels of each square


# ------------------------------------------------------------------ the target


def target_strokes() -> list[tuple[list[tuple[float, float]], bool]]:
    """An original abstract emblem in unit coordinates: (points, closed)."""
    circle = [(0.5 + 0.40 * math.cos(2 * math.pi * i / 96), 0.5 + 0.40 * math.sin(2 * math.pi * i / 96))
              for i in range(96)]
    triangle = [(0.5, 0.24), (0.66, 0.46), (0.34, 0.46)]
    wave = [(0.22 + 0.56 * i / 60, 0.62 + 0.07 * math.sin(2 * math.pi * 2 * i / 60)) for i in range(61)]
    return [(circle, True), (triangle, True), (wave, False)]


def _closed(points, closed):
    return list(points) + [points[0]] if closed else list(points)


def score_drawing(drawn: list[list[tuple[float, float]]], size: int = DRAW_SIZE, tol_frac: float = 0.025) -> dict:
    """F1 of drawn ink vs target outline, both within a pixel tolerance."""

    def raster(strokes) -> Image.Image:
        img = Image.new("L", (size, size), 0)
        d = ImageDraw.Draw(img)
        for pts in strokes:
            if len(pts) >= 2:
                d.line([(x, y) for x, y in pts], fill=255, width=3)
            elif len(pts) == 1:
                d.point(pts[0], fill=255)
        return img

    target = raster([[(x * size, y * size) for x, y in _closed(p, c)] for p, c in target_strokes()])
    ink = raster(drawn)
    tol = max(1, round(size * tol_frac))
    grow = ImageFilter.MaxFilter(2 * tol + 1)

    def count(img):
        return sum(img.histogram()[1:])

    ink_n, tgt_n = count(ink), count(target)
    if ink_n == 0:
        return {"f1": 0.0, "precision": 0.0, "recall": 0.0, "tolerance_px": tol}
    precision = count(ImageChops.multiply(ink, target.filter(grow))) / ink_n
    recall = count(ImageChops.multiply(target, ink.filter(grow))) / tgt_n
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return {"f1": round(f1, 3), "precision": round(precision, 3), "recall": round(recall, 3), "tolerance_px": tol}


def score_typing(expected: str, actual: str) -> dict:
    a = actual.replace("\r\n", "\n").strip()
    e = expected.strip()
    return {"exact": a == e, "similarity": round(difflib.SequenceMatcher(None, e, a).ratio(), 3)}


def click_targets(seed: int = 7, w: int = 900, h: int = 420) -> list[tuple[int, int]]:
    rng = random.Random(seed)
    pts: list[tuple[int, int]] = []
    while len(pts) < 8:
        p = (rng.randint(40, w - 40), rng.randint(40, h - 40))
        if all(math.dist(p, q) > 110 for q in pts):
            pts.append(p)
    return pts


# ------------------------------------------------------------------ widgets


class TargetView(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(DRAW_SIZE, DRAW_SIZE)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        p.setPen(QPen(QColor("#c7c7cc"), 2))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.setPen(QPen(QColor("black"), 3))
        for pts, closed in target_strokes():
            pts = _closed(pts, closed)
            for a, b in zip(pts, pts[1:]):
                p.drawLine(QPointF(a[0] * DRAW_SIZE, a[1] * DRAW_SIZE), QPointF(b[0] * DRAW_SIZE, b[1] * DRAW_SIZE))


class DrawCanvas(QWidget):
    """Records pointer strokes in local logical coordinates."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(DRAW_SIZE, DRAW_SIZE)
        self.setMouseTracking(False)
        self.strokes: list[list[tuple[float, float]]] = []
        self._active = False

    def clear(self):
        self.strokes = []
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._active = True
            self.strokes.append([(e.position().x(), e.position().y())])
            self.update()

    def mouseMoveEvent(self, e):
        if self._active:
            self.strokes[-1].append((e.position().x(), e.position().y()))
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._active:
            self._active = False
            self.strokes[-1].append((e.position().x(), e.position().y()))
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        p.setPen(QPen(QColor("#0a84ff"), 2))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.setPen(QPen(QColor("black"), 3))
        for st in self.strokes:
            for a, b in zip(st, st[1:]):
                p.drawLine(QPointF(*a), QPointF(*b))


class ClickBoard(QWidget):
    R = 24

    def __init__(self):
        super().__init__()
        self.setFixedSize(900, 420)
        self.targets = click_targets()
        self.clicks: list[Optional[int]] = []  # index hit, or None for a miss

    def clear(self):
        self.clicks = []
        self.update()

    def mousePressEvent(self, e):
        pos = (e.position().x(), e.position().y())
        hit = next((i for i, t in enumerate(self.targets) if math.dist(pos, t) <= self.R), None)
        self.clicks.append(hit)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#f2f2f7"))
        f = QFont()
        f.setPointSize(14)
        f.setBold(True)
        p.setFont(f)
        hits = {c for c in self.clicks if c is not None}
        for i, (x, y) in enumerate(self.targets):
            p.setBrush(QColor("#30d158") if i in hits else QColor("#0a84ff"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(x, y), self.R, self.R)
            p.setPen(QColor("white"))
            p.drawText(int(x - self.R), int(y - self.R), 2 * self.R, 2 * self.R, Qt.AlignCenter, str(i + 1))

    def score(self) -> dict:
        in_order = 0
        for c in self.clicks:
            if c == in_order:
                in_order += 1
        return {"in_order": in_order, "of": len(self.targets), "clicks": len(self.clicks),
                "misses": sum(1 for c in self.clicks if c is None)}


class FormPage(QWidget):
    def __init__(self):
        super().__init__()
        outer = QHBoxLayout(self)
        card = QLabel("<b>Customer details</b><br><br>" + "<br>".join(
            f"{k}: <b>{v}</b>" for k, v in FORM_DATA.items()))
        card.setStyleSheet("font-size: 17px; background: #f2f2f7; padding: 16px;")
        card.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        outer.addWidget(card, 1)
        form = QWidget()
        fl = QFormLayout(form)
        fl.setVerticalSpacing(14)
        self.fields: dict[str, QWidget] = {}
        for key in ("Full name", "Email", "Phone", "City"):
            w = QLineEdit()
            w.setAccessibleName(key)
            fl.addRow(key, w)
            self.fields[key] = w
        self.country = QComboBox()
        self.country.addItems(COUNTRIES)
        self.country.setAccessibleName("Country")
        fl.addRow("Country", self.country)
        plan_box = QWidget()
        pl = QHBoxLayout(plan_box)
        pl.setContentsMargins(0, 0, 0, 0)
        self.plans = QButtonGroup(self)
        for name in PLANS:
            rb = QRadioButton(name)
            rb.setAccessibleName(name)
            self.plans.addButton(rb)
            pl.addWidget(rb)
        fl.addRow("Plan", plan_box)
        self.newsletter = QCheckBox("Send me the newsletter")
        self.newsletter.setAccessibleName("Newsletter")
        fl.addRow("Newsletter", self.newsletter)
        self.start = QLineEdit()
        self.start.setPlaceholderText("YYYY-MM-DD")
        self.start.setAccessibleName("Start date")
        fl.addRow("Start date", self.start)
        self.notes = QPlainTextEdit()
        self.notes.setAccessibleName("Notes")
        self.notes.setFixedHeight(90)
        fl.addRow("Notes", self.notes)
        self.submit = QPushButton("Submit")
        self.submit.setAccessibleName("Submit")
        self.submit.clicked.connect(self._on_submit)
        fl.addRow("", self.submit)
        form.setStyleSheet("font-size: 16px;")
        outer.addWidget(form, 2)
        self.submitted: Optional[dict] = None

    def values(self) -> dict:
        checked = self.plans.checkedButton()
        return {
            **{k: w.text().strip() for k, w in self.fields.items()},
            "Country": self.country.currentText(),
            "Plan": checked.text() if checked else "",
            "Newsletter": "Yes" if self.newsletter.isChecked() else "No",
            "Start date": self.start.text().strip(),
            "Notes": self.notes.toPlainText().strip(),
        }

    def _on_submit(self):
        self.submitted = self.values()

    def clear(self):
        for w in self.fields.values():
            w.clear()
        self.country.setCurrentIndex(0)
        self.plans.setExclusive(False)
        for b in self.plans.buttons():
            b.setChecked(False)
        self.plans.setExclusive(True)
        self.newsletter.setChecked(False)
        self.start.clear()
        self.notes.clear()
        self.submitted = None

    def score(self) -> dict:
        got = self.submitted or {}
        correct = sum(1 for k, v in FORM_DATA.items() if got.get(k) == v)
        return {"correct": correct, "of": len(FORM_DATA), "submitted": self.submitted is not None,
                "wrong": [k for k, v in FORM_DATA.items() if self.submitted is not None and got.get(k) != v]}


class TablePage(QWidget):
    PRICE_COL = 2

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Item", "Qty", "Price"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setStyleSheet("font-size: 15px;")
        self.table.setAccessibleName("Products")
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Total quantity"))
        self.total = QLineEdit()
        self.total.setAccessibleName("Total quantity")
        self.total.setFixedWidth(160)
        self.total.returnPressed.connect(self._on_total)
        row.addWidget(self.total)
        row.addStretch(1)
        lay.addLayout(row)
        self.entered: Optional[str] = None
        self.clear()

    def clear(self):
        self.table.setSortingEnabled(False)
        rows = table_rows()
        self.table.setRowCount(len(rows))
        for r, (name, qty, price) in enumerate(rows):
            self.table.setItem(r, 0, QTableWidgetItem(name))
            q = QTableWidgetItem()
            q.setData(Qt.DisplayRole, qty)
            self.table.setItem(r, 1, q)
            p = QTableWidgetItem()
            p.setData(Qt.DisplayRole, price)
            self.table.setItem(r, 2, p)
        hdr = self.table.horizontalHeader()
        hdr.setSortIndicator(0, Qt.AscendingOrder)
        # a first click on Price sorts ascending, so highest-first needs a second click
        self.table.horizontalHeaderItem(self.PRICE_COL).setData(Qt.InitialSortOrderRole, Qt.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.sortItems(0, Qt.AscendingOrder)
        self.total.clear()
        self.entered = None

    def _on_total(self):
        self.entered = self.total.text().strip()

    def prices_in_view(self) -> list[float]:
        return [float(self.table.item(r, self.PRICE_COL).data(Qt.DisplayRole)) for r in range(self.table.rowCount())]

    def score(self) -> dict:
        prices = self.prices_in_view()
        expected = str(sum(q for _, q, _ in table_rows()))
        return {"sorted_desc": all(a >= b for a, b in zip(prices, prices[1:])),
                "total_correct": self.entered == expected, "entered": self.entered}


class CodesWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FreeFall Codes")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Codes to copy:"))
        self.view = QPlainTextEdit("\n".join(window_codes()))
        self.view.setReadOnly(True)
        self.view.setStyleSheet("font-size: 20px; font-family: Consolas, monospace;")
        self.view.setAccessibleName("Codes")
        lay.addWidget(self.view)


class WindowsPage(QWidget):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Codes from the 'FreeFall Codes' window, one per line:"))
        self.box = QPlainTextEdit()
        self.box.setStyleSheet("font-size: 18px; border: 2px solid #0a84ff;")
        self.box.setAccessibleName("Codes box")
        lay.addWidget(self.box, 1)
        self.done = QPushButton("Done")
        self.done.setAccessibleName("Done")
        self.done.clicked.connect(self._on_done)
        lay.addWidget(self.done, 0, Qt.AlignLeft)
        self.finished: Optional[list[str]] = None

    def _on_done(self):
        self.finished = [l.strip() for l in self.box.toPlainText().splitlines() if l.strip()]

    def clear(self):
        self.box.clear()
        self.finished = None

    def score(self) -> dict:
        got = self.finished or []
        codes = window_codes()
        return {"matched": sum(1 for c in codes if c in got), "of": len(codes),
                "in_order": got == codes, "done": self.finished is not None}



class BenchWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FreeFall Benchmark")
        self.setStyleSheet("QWidget { background: #ffffff; color: #1c1c1e; } QLabel#title { font-size: 20px; font-weight: 600; }")
        lay = QVBoxLayout(self)
        self.title = QLabel("")
        self.title.setObjectName("title")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        draw = QWidget()
        dl = QHBoxLayout(draw)
        self.target = TargetView()
        self.canvas = DrawCanvas()
        dl.addStretch(1)
        dl.addWidget(self.target)
        dl.addSpacing(60)
        dl.addWidget(self.canvas)
        dl.addStretch(1)
        self.stack.addWidget(draw)

        typ = QWidget()
        tl = QVBoxLayout(typ)
        src = QLabel(PARAGRAPH)
        src.setStyleSheet("font-size: 18px; background: #f2f2f7; padding: 12px;")
        src.setTextInteractionFlags(Qt.NoTextInteraction)
        self.editor = QPlainTextEdit()
        self.editor.setStyleSheet("font-size: 18px; border: 2px solid #0a84ff;")
        tl.addWidget(src)
        tl.addWidget(self.editor, 1)
        self.stack.addWidget(typ)

        clk = QWidget()
        cl = QHBoxLayout(clk)
        self.board = ClickBoard()
        cl.addStretch(1)
        cl.addWidget(self.board)
        cl.addStretch(1)
        self.stack.addWidget(clk)

        self.form = FormPage()
        self.stack.addWidget(self.form)
        self.table_page = TablePage()
        self.stack.addWidget(self.table_page)
        self.windows_page = WindowsPage()
        self.stack.addWidget(self.windows_page)
        self.codes = CodesWindow()
        self._full_geometry = None

    def show_task(self, task: str) -> None:
        self.canvas.clear()
        self.editor.clear()
        self.board.clear()
        self.form.clear()
        self.table_page.clear()
        self.windows_page.clear()
        self.stack.setCurrentIndex(TASKS.index(task))
        self._arrange(task == "windows")
        self.title.setText({
            "draw": "Copy the drawing on the left into the empty square on the right.",
            "type": "Type the text below into the text box.",
            "click": "Click the circles in order, 1 to 8.",
            "form": "Fill in the form with the customer details, then click Submit.",
            "table": "Sort by Price, highest first, then enter the total quantity and press Enter.",
            "windows": "Copy the codes from the 'FreeFall Codes' window into the box below, then click Done.",
        }[task])

    def _arrange(self, two_windows: bool) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        if two_windows:
            self.setGeometry(g.x(), g.y(), int(g.width() * 0.6), g.height())
            self.codes.setGeometry(g.x() + int(g.width() * 0.64), g.y() + 120, int(g.width() * 0.32), 360)
            self.codes.show()
        else:
            self.codes.hide()
            self.setGeometry(g)

    def score(self, task: str) -> dict:
        if task == "draw":
            return score_drawing(self.canvas.strokes)
        if task == "type":
            return score_typing(PARAGRAPH, self.editor.toPlainText())
        if task == "form":
            return self.form.score()
        if task == "table":
            return self.table_page.score()
        if task == "windows":
            return self.windows_page.score()
        return self.board.score()

    # logical widget coordinates -> physical screen pixels
    def to_physical(self, widget: QWidget, x: float, y: float, monitor_left: int, monitor_top: int) -> tuple[int, int]:
        screen = widget.screen() or QGuiApplication.primaryScreen()
        g = widget.mapToGlobal(QPointF(x, y))
        sg = screen.geometry()
        dpr = screen.devicePixelRatio() or 1.0
        return monitor_left + round((g.x() - sg.x()) * dpr), monitor_top + round((g.y() - sg.y()) * dpr)


# ------------------------------------------------------------------ scripted player


class ScriptedPlayer(Backend):
    """Solves the benchmark perfectly, without a model. For CI."""

    name = "scripted"

    def __init__(self, window: BenchWindow, executor: Executor, task_ref: dict):
        self.w = window
        self.ex = executor
        self.task_ref = task_ref
        self._done = False

    def reset(self):
        self._done = False

    def add_user_message(self, text, frame, note=""):
        self._done = False

    def add_interruption(self, user_text):
        pass

    def add_results(self, results, user_text):
        self._done = True

    def _model_xy(self, widget, x, y):
        mon = self.ex.capturer.monitor_rect()
        px, py = self.w.to_physical(widget, x, y, mon.left, mon.top)
        assert self.ex.geometry is not None
        g = self.ex.geometry
        return ((px - g.monitor.left) / g.sx, (py - g.monitor.top) / g.sy)

    def step(self, speed, cancel, cb) -> StepResult:
        if self._done:
            return StepResult([], "done", model_s=0.0, first_event_s=0.0)
        task = self.task_ref["task"]
        if task == "draw":
            strokes = []
            for pts, closed in target_strokes():
                strokes.append({"points": [list(self._model_xy(self.w.canvas, x * DRAW_SIZE, y * DRAW_SIZE)) for x, y in pts],
                                "closed": closed})
            calls = [ToolCall("d1", "action", [custom_tool_to_action("draw_path", {"strokes": strokes})])]
        elif task == "type":
            x, y = self._model_xy(self.w.editor, 40, 20)
            calls = [
                ToolCall("t1", "computer", [Action("click", x, y)]),
                ToolCall("t2", "action", [custom_tool_to_action("paste_text", {"text": PARAGRAPH})]),
            ]
        elif task == "click":
            calls = [ToolCall(f"c{i}", "computer", [Action("click", *self._model_xy(self.w.board, tx, ty))])
                     for i, (tx, ty) in enumerate(self.w.board.targets)]
        elif task == "form":
            calls = self._form_calls()
        elif task == "table":
            calls = self._table_calls()
        else:
            calls = self._windows_calls()
        return StepResult(calls, "", model_s=0.0, first_event_s=0.0)

    def _center(self, widget):
        return self._model_xy(widget, widget.width() / 2, widget.height() / 2)

    def _click(self, cid, widget, x=None, y=None):
        pt = self._center(widget) if x is None else self._model_xy(widget, x, y)
        return ToolCall(cid, "computer", [Action("click", *pt)])

    def _paste(self, cid, text):
        return ToolCall(cid, "action", [custom_tool_to_action("paste_text", {"text": text})])

    def _form_calls(self):
        f = self.w.form
        calls = []
        for i, key in enumerate(("Full name", "Email", "Phone", "City")):
            calls += [self._click(f"f{i}", f.fields[key]), self._paste(f"p{i}", FORM_DATA[key])]
        calls += [
            self._click("cb", f.country),
            ToolCall("esc", "computer", [Action("key", combo="escape")]),
            ToolCall("ctry", "computer", [Action("type", text=FORM_DATA["Country"])]),
            self._click("plan", next(b for b in f.plans.buttons() if b.text() == FORM_DATA["Plan"]), 8, 10),
            self._click("news", f.newsletter, 8, f.newsletter.height() / 2),
            self._click("date", f.start), self._paste("pd", FORM_DATA["Start date"]),
            self._click("notes", f.notes), self._paste("pn", FORM_DATA["Notes"]),
            self._click("submit", f.submit),
        ]
        return calls

    def _table_calls(self):
        t = self.w.table_page
        hdr = t.table.horizontalHeader()
        col = TablePage.PRICE_COL
        x = hdr.sectionViewportPosition(col) + hdr.sectionSize(col) / 2
        y = hdr.height() / 2
        total = str(sum(q for _, q, _ in table_rows()))
        return [
            self._click("h1", hdr.viewport(), x, y),
            # longer than the Windows double-click time (500 ms), or the second click reads as a double-click
            ToolCall("w", "computer", [Action("wait", duration=0.7)]),
            self._click("h2", hdr.viewport(), x, y),
            self._click("tot", t.total),
            ToolCall("ty", "computer", [Action("type", text=total)]),
            ToolCall("en", "computer", [Action("key", combo="enter")]),
        ]

    def _windows_calls(self):
        p = self.w.windows_page
        return [self._click("box", p.box), self._paste("pc", "\n".join(window_codes())),
                self._click("done", p.done)]


# ------------------------------------------------------------------ runner


class ConsoleEvents(SessionEvents):
    def __init__(self):
        self.t0 = time.perf_counter()
        self.errors: list[str] = []

    def _p(self, s: str) -> None:
        print(f"  [{time.perf_counter() - self.t0:7.2f}s] {s}", flush=True)

    def state(self, state, detail=""):
        self._p(f"state: {state.value}{' - ' + detail if detail else ''}")

    def action(self, d):
        self._p(f"action: {d}")

    def reply(self, text):
        self._p(f"reply: {text[:120]}")

    def error(self, message):
        self.errors.append(message)
        self._p(f"ERROR: {message}")


@dataclass
class BenchConfig:
    tasks: list[str] = field(default_factory=lambda: list(TASKS))
    speed: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    runs: int = 1
    timeout_s: float = 240.0
    max_steps: int = 80
    scripted: bool = False


def summarize(stats: list[dict]) -> dict:
    model = [s["model_s"] for s in stats if s.get("model_s") is not None]
    first = [s["first_event_s"] for s in stats if s.get("first_event_s") is not None]
    return {
        "steps": len(stats),
        "model_s_total": round(sum(model), 2),
        "model_s_mean": round(sum(model) / len(model), 2) if model else None,
        "first_event_s_mean": round(sum(first) / len(first), 2) if first else None,
        "exec_s_total": round(sum(s.get("exec_s") or 0 for s in stats), 2),
        "actions": sum(s.get("actions") or 0 for s in stats),
        "pipelined": sum(s.get("pipelined") or 0 for s in stats),
        "ui_s_total": round(sum(s.get("ui_s") or 0 for s in stats), 2),
        "precise_steps": sum(1 for s in stats if s.get("precise")),
        "input_tokens": sum(s.get("input_tokens") or 0 for s in stats),
        "output_tokens": sum(s.get("output_tokens") or 0 for s in stats),
    }


def run_benchmark(cfg: BenchConfig) -> int:
    winutil.set_dpi_awareness()
    app = QApplication.instance() or QApplication(sys.argv)
    settings = Settings.load()
    if cfg.speed:
        settings.speed = cfg.speed
    if cfg.provider:
        settings.provider = cfg.provider
    if cfg.model:
        if settings.provider == "openai":
            settings.openai_model = cfg.model
        else:
            settings.anthropic_model = cfg.model

    window = BenchWindow()
    screen = QGuiApplication.primaryScreen()
    window.setGeometry(screen.availableGeometry())
    window.show()

    capturer = ScreenCapturer(1)
    executor = Executor(default_driver(), capturer, blocked_apps=[])
    events = ConsoleEvents()
    task_ref = {"task": cfg.tasks[0]}

    def factory() -> Backend:
        if cfg.scripted:
            return ScriptedPlayer(window, executor, task_ref)
        prompt = system_prompt(os_name=current_os(), confirm=False, auto_screenshot=True)
        if settings.provider == "openai":
            from .agent.openai_backend import OpenAIBackend

            return OpenAIBackend(settings.openai_model, prompt, get_api_key("openai"), confirm_tool=False)
        from .agent.anthropic_backend import AnthropicBackend

        return AnthropicBackend(settings.anthropic_model, prompt, get_api_key("anthropic"), confirm_tool=False)

    session = Session(factory, executor, events, speed_name=lambda: settings.speed, max_steps=cfg.max_steps)
    queue = [(t, r) for r in range(cfg.runs) for t in cfg.tasks]
    results: list[dict] = []
    state = {"current": None, "deadline": 0.0}

    def start_next():
        if not queue:
            finish()
            return
        task, run = queue.pop(0)
        task_ref["task"] = task
        window.show_task(task)
        window.raise_()
        window.activateWindow()
        winutil.activate(int(window.winId()))
        state["current"] = (task, run)
        print(f"\n== {task} (run {run + 1}) ==", flush=True)
        QTimer.singleShot(600, lambda: (session.new_conversation(), session.submit(PROMPTS[task]),
                                        state.update(deadline=time.perf_counter() + cfg.timeout_s),
                                        QTimer.singleShot(200, poll)))

    def poll():
        if session.busy:
            if time.perf_counter() > state["deadline"]:
                print("  timeout - stopping", flush=True)
                session.stop()
            QTimer.singleShot(150, poll)
            return
        QTimer.singleShot(400, record)  # let the last input events land

    def record():
        task, run = state["current"]
        wall = (session.task_ended or time.perf_counter()) - session.task_started
        entry = {"task": task, "run": run + 1, "wall_s": round(wall, 2), "score": window.score(task),
                 **summarize(session.stats), "errors": list(events.errors)}
        events.errors.clear()
        results.append(entry)
        print(f"  -> {json.dumps(entry['score'], ensure_ascii=False)}  wall {entry['wall_s']}s, "
              f"{entry['steps']} steps", flush=True)
        start_next()

    def finish():
        mon = capturer.monitor_rect()
        report = {
            "freefall": __import__("freefall").__version__,
            "when": time.strftime("%Y-%m-%d %H:%M:%S"),
            "provider": "scripted" if cfg.scripted else settings.provider,
            "model": None if cfg.scripted else (settings.openai_model if settings.provider == "openai" else settings.anthropic_model),
            "speed": settings.speed,
            "screen": f"{mon.width}x{mon.height}",
            "results": results,
        }
        out = app_dir() / "benchmarks"
        out.mkdir(parents=True, exist_ok=True)
        path = out / time.strftime("bench_%Y%m%d_%H%M%S.json")
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print("\n" + format_table(results))
        print(f"\nReport saved to {path}")
        state["exit"] = 0
        if cfg.scripted and not scripted_ok(results):
            print("Scripted run below expected accuracy.")
            state["exit"] = 1
        app.quit()

    QTimer.singleShot(800, start_next)
    app.exec()
    return state.get("exit", 1)


def scripted_ok(results: list[dict]) -> bool:
    for r in results:
        s = r["score"]
        if r["task"] == "draw" and s["f1"] < 0.9:
            return False
        if r["task"] == "type" and not s["exact"]:
            return False
        if r["task"] == "click" and s["in_order"] != s["of"]:
            return False
        if r["task"] == "form" and (s["correct"] != s["of"] or not s["submitted"]):
            return False
        if r["task"] == "table" and not (s["sorted_desc"] and s["total_correct"]):
            return False
        if r["task"] == "windows" and not (s["in_order"] and s["done"]):
            return False
    return True


def format_table(results: list[dict]) -> str:
    rows = [("task", "run", "score", "wall s", "steps", "model s", "1st token s", "exec s", "pipelined", "out tok")]
    for r in results:
        s = r["score"]
        t = r["task"]
        if t == "draw":
            score = f"F1 {s['f1']}"
        elif t == "type":
            score = f"sim {s['similarity']}{' exact' if s['exact'] else ''}"
        elif t == "click":
            score = f"{s['in_order']}/{s['of']} ({s['misses']} miss)"
        elif t == "form":
            score = f"{s['correct']}/{s['of']}{' submitted' if s['submitted'] else ' not submitted'}"
        elif t == "table":
            score = f"{'sorted' if s['sorted_desc'] else 'unsorted'}, total {'ok' if s['total_correct'] else 'wrong'}"
        else:
            score = f"{s['matched']}/{s['of']}{' in order' if s['in_order'] else ''}{'' if s['done'] else ' not done'}"
        rows.append((r["task"], str(r["run"]), score, str(r["wall_s"]), str(r["steps"]),
                     str(r["model_s_total"]), str(r["first_event_s_mean"]), str(r["exec_s_total"]),
                     str(r["pipelined"]), str(r["output_tokens"])))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, widths)) for row in rows)
