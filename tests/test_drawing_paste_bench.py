"""draw_path, paste_text, precise mode, and the benchmark scoring."""

import math
import threading
from types import SimpleNamespace as NS

import pytest

from freefall.actions import Action
from freefall.agent.anthropic_backend import AnthropicBackend
from freefall.agent.base import CallResult, StepResult, StreamCallbacks, ToolCall, custom_tool_to_action
from freefall.agent.openai_backend import OpenAIBackend
from freefall.geometry import MAX_VISUAL_TOKENS, catmull_rom, densify, visual_tokens
from freefall.speed import get_speed

from test_backends import FakeAnthropic, FakeResponses, FakeStream, msg, tool_use
from test_session import Events, Script, make


# ----------------------------------------------------------------- geometry


def test_catmull_rom_passes_through_points_and_is_dense():
    pts = [(0, 0), (100, 0), (100, 100), (0, 100)]
    out = catmull_rom(pts, closed=True, spacing=4)
    for p in pts:
        assert min(math.dist(p, q) for q in out) < 1e-6
    assert all(math.dist(a, b) < 12 for a, b in zip(out, out[1:]))
    assert out[-1] == pts[0]


def test_densify_bounds_step():
    out = densify([(0, 0), (100, 0), (100, 3)], max_step=4)
    assert out[0] == (0, 0) and out[-1] == (100, 3)
    assert all(math.dist(a, b) <= 4.0001 for a, b in zip(out, out[1:]))


# ----------------------------------------------------------------- validation


def test_custom_tool_validation():
    a = custom_tool_to_action("draw_path", {"strokes": [{"points": [[0, 0], [5, 5], [9, 1]], "closed": True}],
                                            "smooth": True, "hold": "shift"})
    assert a.kind == "path" and a.closed == [True] and a.smooth and a.modifiers == ["shift"]
    assert custom_tool_to_action("paste_text", {"text": "שלום"}).text == "שלום"
    for bad in [{}, {"strokes": []}, {"strokes": [{"points": [[1, 1]]}]},
                {"strokes": [{"points": [[1, 1], [2]]}]}, {"strokes": [{"points": [[1, 1], ["x", 2]]}]},
                {"strokes": [{"points": [[1, 1], [float("nan"), 2]]}]}]:
        with pytest.raises((ValueError, TypeError)):
            custom_tool_to_action("draw_path", bad)
    with pytest.raises(ValueError):
        custom_tool_to_action("paste_text", {"text": ""})


# ----------------------------------------------------------------- executor


def test_draw_path_strokes_and_always_releases(executor):
    executor.screenshot()
    a = custom_tool_to_action("draw_path", {"strokes": [
        {"points": [[10, 10], [200, 10]]},
        {"points": [[10, 50], [60, 90], [120, 50]], "closed": True},
    ], "smooth": True})
    r = executor.run(a)
    ev = executor.driver.events
    assert r.ok and "2 strokes" in r.text
    downs = [i for i, e in enumerate(ev) if e == ("button", "left", True)]
    ups = [i for i, e in enumerate(ev) if e == ("button", "left", False)]
    assert len(downs) == 2 and len(ups) == 2 and downs[0] < ups[0] < downs[1] < ups[1]
    for d, u in zip(downs, ups):  # dense movement only while the button is held
        held = [e[1:] for e in ev[d:u] if e[0] == "move"]
        assert len(held) > 5
        assert all(math.dist(a, b) <= 6 for a, b in zip(held, held[1:]))


def test_draw_path_abort_between_strokes(executor):
    executor.screenshot()
    calls = {"n": 0}

    def abort():
        calls["n"] += 1
        return calls["n"] > 1  # allow the first stroke only

    executor.should_abort = abort
    r = executor.run(custom_tool_to_action("draw_path", {"strokes": [{"points": [[1, 1], [9, 9]]}] * 3}))
    assert not r.ok and "1 of 3" in r.text
    ev = executor.driver.events
    assert ev.count(("button", "left", True)) == ev.count(("button", "left", False)) == 1


def test_paste_restores_clipboard(executor):
    executor.driver.clipboard = "user's own clipboard"
    r = executor.run(Action("paste", text="line 1\nשורה 2"))
    ev = executor.driver.events
    assert r.ok
    i_set = ev.index(("clipboard", "line 1\nשורה 2"))
    i_v = ev.index(("key", "v", True))
    assert i_set < i_v
    assert ev[-1] == ("clipboard", "user's own clipboard")


def test_precise_screenshots_use_full_budget(executor):
    executor.precise = False
    small = executor.screenshot()
    executor.precise = True
    big = executor.screenshot()
    assert visual_tokens(big.width, big.height) <= MAX_VISUAL_TOKENS
    assert big.width > small.width
    assert (big.width, big.height) == (2560, 1440)  # 1440p fits the budget at native size


# ----------------------------------------------------------------- session


def test_session_enables_precise_mode_after_drawing(executor):
    draw = ToolCall("d", "action", [custom_tool_to_action("draw_path", {"strokes": [{"points": [[1, 1], [50, 50]]}]})])
    s, be, ev = make(executor, [StepResult([draw], ""), StepResult([], "done")])
    s.submit("draw")
    s.wait(5)
    results = be.log[1][1]
    assert results[0][1] is True and results[0][3] is True  # screenshot attached to the action result
    assert s.stats[0]["actions"] == 1 and s.stats[0]["precise"] is False
    assert executor.precise is True


def test_openai_custom_tool_result_has_no_frame_requirement(executor):
    paste = ToolCall("p", "action", [Action("paste", text="hello")])
    s, be, ev = make(executor, [StepResult([paste], ""), StepResult([], "ok")])
    be.needs_frame_per_computer_call = True
    s.submit("x")
    s.wait(5)
    assert be.log[1][1][0][:2] == ("p", True)


# ----------------------------------------------------------------- backends


def test_backends_parse_custom_tools():
    fake = FakeAnthropic([FakeStream([], msg([
        tool_use("a", "draw_path", {"strokes": [{"points": [[1, 2], [3, 4]]}]}, toolset=None),
        tool_use("b", "paste_text", {"text": "hi"}, toolset=None),
        tool_use("c", "draw_path", {"strokes": "nope"}, toolset=None),
    ]))])
    be = AnthropicBackend("claude-opus-5-5", "sys", client=fake)
    be.add_user_message("x", None)
    res = be.step(get_speed("default"), threading.Event(), StreamCallbacks())
    assert [c.kind for c in res.calls] == ["action", "action", "action"]
    assert res.calls[0].actions[0].kind == "path" and res.calls[1].actions[0].text == "hi"
    assert res.calls[2].error
    assert res.model_s is not None
    be.add_results([CallResult("a", True), CallResult("b", True), CallResult("c", False, "bad")], None)
    assert all("toolset_name" not in b for b in be.messages[-1]["content"])

    response = NS(id="r1", usage=NS(input_tokens=10, output_tokens=5), output=[
        NS(type="function_call", call_id="f1", name="draw_path",
           arguments='{"strokes": [{"points": [[1, 2], [3, 4]], "closed": false}]}'),
    ])
    responses = FakeResponses([[NS(type="response.completed", response=response)]])
    ob = OpenAIBackend("gpt-x", "sys", client=NS(responses=responses))
    ob.add_user_message("x", None)
    res = ob.step(get_speed("default"), threading.Event(), StreamCallbacks())
    assert res.calls[0].kind == "action" and res.output_tokens == 5
    assert {t.get("name") for t in responses.requests[0]["tools"]} >= {"draw_path", "paste_text"}
    ob.add_results([CallResult("f1", True, "Drew 1 stroke.")], None)
    assert ob.pending[0] == {"type": "function_call_output", "call_id": "f1", "output": "Drew 1 stroke."}


# ----------------------------------------------------------------- benchmark


def test_drawing_score():
    from freefall.bench import DRAW_SIZE, score_drawing, target_strokes

    perfect = [[(x * DRAW_SIZE, y * DRAW_SIZE) for x, y in (pts + [pts[0]] if c else pts)]
               for pts, c in target_strokes()]
    assert score_drawing(perfect)["f1"] > 0.97
    shifted = [[(x + 4, y + 3) for x, y in st] for st in perfect]
    assert score_drawing(shifted)["f1"] > 0.9  # within tolerance
    far = [[(x + 60, y) for x, y in st] for st in perfect]
    assert score_drawing(far)["f1"] < 0.5
    partial = perfect[:1]  # only the circle
    s = score_drawing(partial)
    assert s["precision"] > 0.95 and s["recall"] < 0.8
    assert score_drawing([])["f1"] == 0.0


def test_typing_and_click_scores():
    from freefall.bench import PARAGRAPH, click_targets, score_typing

    assert score_typing(PARAGRAPH, PARAGRAPH.replace("\n", "\r\n"))["exact"]
    assert score_typing(PARAGRAPH, PARAGRAPH[:-5])["similarity"] > 0.9
    t = click_targets()
    assert len(t) == 8 and all(math.dist(a, b) > 110 for i, a in enumerate(t) for b in t[i + 1:])


def test_bench_widgets_record_input():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from freefall.bench import BenchWindow

    app = QApplication.instance() or QApplication([])
    w = BenchWindow()
    w.show_task("draw")
    w.show()
    QTest.mousePress(w.canvas, Qt.LeftButton, Qt.NoModifier, QPoint(10, 10))
    QTest.mouseMove(w.canvas, QPoint(100, 100))
    QTest.mouseRelease(w.canvas, Qt.LeftButton, Qt.NoModifier, QPoint(200, 50))
    assert len(w.canvas.strokes) == 1 and w.canvas.strokes[0][0] == (10, 10)
    w.show_task("click")
    for x, y in w.board.targets:
        QTest.mouseClick(w.board, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
    QTest.mouseClick(w.board, Qt.LeftButton, Qt.NoModifier, QPoint(1, 1))
    assert w.score("click") == {"in_order": 8, "of": 8, "clicks": 9, "misses": 1}
    w.close()


def test_multistep_pages_score_correctly():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from freefall.bench import FORM_DATA, BenchWindow, table_rows, window_codes

    app = QApplication.instance() or QApplication([])
    w = BenchWindow()
    w.show()

    # form: empty submit scores 0, a correct fill scores 9/9
    w.show_task("form")
    assert w.score("form")["submitted"] is False
    f = w.form
    for k in ("Full name", "Email", "Phone", "City"):
        f.fields[k].setText(FORM_DATA[k])
    f.country.setCurrentText(FORM_DATA["Country"])
    next(b for b in f.plans.buttons() if b.text() == "Pro").setChecked(True)
    f.newsletter.setChecked(True)
    f.start.setText(FORM_DATA["Start date"])
    f.notes.setPlainText(FORM_DATA["Notes"])
    QTest.mouseClick(f.submit, Qt.LeftButton)
    assert w.score("form") == {"correct": 9, "of": 9, "submitted": True, "wrong": []}

    # table: first header click sorts ascending, second descending
    w.show_task("table")
    t = w.table_page
    assert not w.score("table")["sorted_desc"]
    hdr = t.table.horizontalHeader()
    x = hdr.sectionViewportPosition(2) + hdr.sectionSize(2) // 2
    QTest.mouseClick(hdr.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(x, hdr.height() // 2))
    prices = t.prices_in_view()
    assert prices == sorted(prices)  # ascending after one click
    QTest.mouseClick(hdr.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(x, hdr.height() // 2))
    t.total.setText(str(sum(q for _, q, _ in table_rows())))
    QTest.keyClick(t.total, Qt.Key_Return)
    sc = w.score("table")
    assert sc["sorted_desc"] and sc["total_correct"]

    # windows: the codes window is shown only for this task
    w.show_task("windows")
    assert w.codes.isVisible()
    w.windows_page.box.setPlainText("\n".join(window_codes()))
    QTest.mouseClick(w.windows_page.done, Qt.LeftButton)
    assert w.score("windows") == {"matched": 5, "of": 5, "in_order": True, "done": True}
    w.show_task("draw")
    assert not w.codes.isVisible()
    w.close()
    w.codes.close()
