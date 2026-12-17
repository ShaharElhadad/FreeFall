"""Shapes (SVG + tracing), draw/trace tools, attachments, long-task resilience, capture exclusion."""

import io
import json
import threading
import zipfile
from types import SimpleNamespace as NS

import numpy as np
import pytest
from PIL import Image, ImageDraw

from freefall import shapes
from freefall.actions import Action
from freefall.agent import base as agent_base
from freefall.agent.anthropic_backend import KEEP_IMAGES, REMOVED_IMAGE, AnthropicBackend
from freefall.agent.base import CallResult, StepResult, StreamCallbacks, ToolCall, custom_tool_to_action
from freefall.agent.openai_backend import OpenAIBackend
from freefall.attachments import load, load_all, summary
from freefall.speed import get_speed
from tests.test_backends import FRAME, FakeAnthropic, FakeStream, msg, tool_use
from tests.test_session import Events, Script, click, make

# ------------------------------------------------------------------- shapes


def test_svg_path_commands_and_transforms():
    sh = shapes.from_svg('<svg viewBox="0 0 100 100"><g transform="translate(10 0) scale(2)">'
                         '<path d="M0 0 h10 v10 H0 z m20 0 l5 5 q5 5 10 0 t10 0 c0 5 5 5 5 0 s5 -5 5 0 '
                         'a5 5 0 0 1 10 0"/></g><circle cx="50" cy="80" r="10"/>'
                         '<polygon points="0,90 10,90 5,99"/></svg>')
    assert len(sh.strokes) == 4
    assert sh.closed == [True, False, True, True]
    sq = sh.strokes[0]
    assert sq[0] == (10.0, 0.0) and (30.0, 20.0) in sq  # translate + scale applied
    x0, y0, x1, y1 = sh.bbox()
    assert 0 <= x0 and y1 <= 100


def test_bare_path_and_errors():
    assert len(shapes.from_svg("M 0 0 L 10 0 L 10 10").strokes) == 1
    with pytest.raises(ValueError):
        shapes.from_svg("<svg><text>hi</text></svg>")
    with pytest.raises(ValueError):
        shapes.from_svg("<svg")


def test_fit_keeps_aspect_and_centres():
    sh = shapes.Shape([[(0, 0), (20, 0), (20, 10), (0, 10)]], [True])
    out = shapes.fit(sh, (100, 100, 300, 300))
    xs = [p[0] for p in out[0]]
    ys = [p[1] for p in out[0]]
    assert (min(xs), max(xs)) == (100, 300) and (min(ys), max(ys)) == (150, 250)
    assert out[0][0] == out[0][-1]  # closed
    stretched = shapes.fit(sh, (0, 0, 100, 100), keep_aspect=False)
    assert max(p[1] for p in stretched[0]) == 100


def ring_image():
    img = Image.new("RGB", (200, 200), "white")
    d = ImageDraw.Draw(img)
    d.ellipse((20, 20, 180, 180), fill=(16, 16, 16))
    d.ellipse((70, 70, 130, 130), fill="white")
    return img


def test_trace_image_finds_outer_and_inner_outline():
    sh = shapes.trace_image(ring_image())
    assert len(sh.strokes) == 2 and all(sh.closed)
    x0, y0, x1, y1 = sh.bbox()
    assert abs(x0 - 20) < 3 and abs(x1 - 180) < 3 and abs((x1 - x0) / (y1 - y0) - 1) < 0.03


def test_trace_transparent_logo():
    img = Image.new("RGBA", (100, 50), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((10, 10, 90, 40), fill=(255, 255, 255, 255))  # white on transparent
    sh = shapes.trace_image(img)
    assert len(sh.strokes) == 1
    assert abs(sh.bbox()[2] - sh.bbox()[0] - 80) < 3


def test_trace_rejects_empty_picture():
    with pytest.raises(ValueError):
        shapes.trace_image(Image.new("RGB", (50, 50), "white"))


# ------------------------------------------------------------ tool plumbing


def test_trace_and_draw_shape_validation():
    a = custom_tool_to_action("trace_shape", {"region": [10, 10, 90, 60]})
    assert a.kind == "trace" and a.region == (10, 10, 90, 60) and a.detail == "medium"
    a = custom_tool_to_action("trace_shape", {"file": "attachment 1", "detail": "high"})
    assert a.file == "attachment 1"
    with pytest.raises(ValueError):
        custom_tool_to_action("trace_shape", {})
    with pytest.raises(ValueError):
        custom_tool_to_action("trace_shape", {"region": [0, 0, 1, 1], "file": "x"})
    a = custom_tool_to_action("draw_shape", {"svg": "M0 0 L1 1", "box": [100, 0, 0, 100]})
    assert a.box == (0, 0, 100, 100) and a.keep_aspect
    with pytest.raises(ValueError):
        custom_tool_to_action("draw_shape", {"box": [0, 0, 10, 10]})


def test_trace_from_screen_then_draw(fake_screen, executor):
    img, rect = fake_screen()
    ImageDraw.Draw(img).ellipse((400, 400, 800, 800), fill=(250, 250, 250))
    frame = executor.screenshot()
    k = frame.width / 2560
    r = executor.run(Action("trace", region=(350 * k, 350 * k, 850 * k, 850 * k)))
    assert r.ok and "Shape 1" in r.text and "width/height 1.0" in r.text
    executor.driver.events.clear()
    r = executor.run(Action("shape", shape_id=1, box=(10, 10, 110, 110)))
    assert r.ok
    ev = executor.driver.events
    assert ev.count(("button", "left", True)) == 1
    assert [e for e in ev if e[0] == "button"][-1] == ("button", "left", False)
    assert executor.run(Action("shape", shape_id=9, box=(0, 0, 10, 10))).ok is False


def test_draw_svg_and_trace_attachment(executor, tmp_path):
    executor.screenshot()
    r = executor.run(Action("shape", svg='<svg viewBox="0 0 10 10"><rect x="1" y="1" width="8" height="8"/>'
                                          '<circle cx="5" cy="5" r="2"/></svg>', box=(0, 0, 200, 200)))
    assert r.ok and "2 strokes" in r.text
    assert executor.driver.events.count(("button", "left", True)) == 2
    path = tmp_path / "logo.png"
    ring_image().save(path)
    executor.attachments = [str(path)]
    r = executor.run(Action("trace", file="attachment 1"))
    assert r.ok and "2 strokes" in r.text
    assert not executor.run(Action("trace", file="attachment 2")).ok


def test_key_sequences_and_helpful_errors(executor):
    executor.screenshot()
    executor.run(Action("key", combo="ctrl+a Delete"))
    ev = executor.driver.events
    assert ("key", "a", True) in ev and ("key", "delete", True) in ev
    r = executor.run(Action("key", combo="hyperspace"))
    assert not r.ok and "Key names" in r.text


# ---------------------------------------------------------------- attachments


def test_load_attachments(tmp_path):
    png = tmp_path / "logo.png"
    Image.new("RGBA", (3000, 1000), (0, 0, 0, 0)).save(png)
    txt = tmp_path / "notes.txt"
    txt.write_text("שלום\nhello", encoding="utf-8")
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    docx = tmp_path / "letter.docx"
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/document.xml", "<w:document><w:p><w:r><w:t>Dear Dana</w:t></w:r></w:p></w:document>")
    a = load(str(png))
    assert a.kind == "image" and a.media_type == "image/png" and "3000x1000" in a.detail
    assert max(Image.open(io.BytesIO(a.data)).size) == 1568
    assert load(str(txt)).text.startswith("שלום")
    assert load(str(pdf)).kind == "pdf"
    assert "Dear Dana" in load(str(docx)).text
    files = load_all([str(png), str(tmp_path / "missing.bin")])
    assert files[1].kind == "file" and "could not be read" in files[1].detail
    s = summary(files, 3)
    assert "Attachment 3:" in s and "Attachment 4:" in s


def test_anthropic_attachments_are_never_pruned(tmp_path):
    png = tmp_path / "a.png"
    Image.new("RGB", (10, 10), "red").save(png)
    be = AnthropicBackend("claude-opus-5-5", "sys", client=FakeAnthropic([]))
    be.add_user_message("draw this", FRAME)
    be.add_files(load_all([str(png), str(tmp_path / "a.png")]))
    for i in range(KEEP_IMAGES + 6):
        be.messages.append({"role": "assistant", "content": []})
        be.add_results([CallResult(f"c{i}", True, frame=FRAME)], None)
    removed = be.prune_images()
    assert removed == 7  # the first screenshot + 6 older results; the attachments stay
    first = be.messages[0]["content"]
    assert sum(1 for b in first if b.get("type") == "image") == 2
    assert first[0] == {"type": "text", "text": REMOVED_IMAGE}


def test_anthropic_drops_old_turns_when_context_is_full():
    be = AnthropicBackend("claude-opus-5-5", "sys", client=FakeAnthropic([]))
    be.add_user_message("long task", None)
    for i in range(30):
        be.messages.append({"role": "assistant", "content": [{"type": "text", "text": str(i)}]})
        be.messages.append({"role": "user", "content": [{"type": "text", "text": f"r{i}"}]})
    assert be.drop_old_turns(12)
    assert len(be.messages) == 1 + 24 and be.messages[1]["role"] == "assistant"
    assert "removed" in be.messages[0]["content"][-1]["text"]


def test_openai_attachments(tmp_path):
    png = tmp_path / "a.png"
    Image.new("RGB", (10, 10), "red").save(png)
    be = OpenAIBackend("gpt-5.4", "sys", client=NS())
    be.add_files(load_all([str(png)]))
    content = be.pending[-1]["content"]
    assert content[0]["type"] == "input_text" and content[1]["type"] == "input_image"
    assert content[1]["image_url"].startswith("data:image/jpeg;base64,")


# ------------------------------------------------------------------ retries


class Overloaded(Exception):
    pass


def test_anthropic_retries_when_overloaded(monkeypatch):
    import anthropic
    import httpx

    monkeypatch.setattr(agent_base, "RETRY_DELAYS", (0,))
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    busy = anthropic.APIStatusError("Overloaded", response=httpx.Response(529, request=req), body=None)
    ok = FakeStream([], msg([NS(type="text", text="done")], stop="end_turn"))
    fake = FakeAnthropic([busy, busy, ok])
    be = AnthropicBackend("claude-opus-5-5", "sys", client=fake)
    be.add_user_message("hi", None)
    notes = []
    r = be.step(get_speed("default"), threading.Event(), StreamCallbacks(on_note=notes.append))
    assert r.text == "done" and not r.error and len(fake.requests) == 3
    assert any("busy" in n for n in notes)


def test_anthropic_overload_after_a_call_ran_is_retryable(monkeypatch):
    import anthropic
    import httpx

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    class Dropping(FakeStream):
        def __iter__(self):
            yield NS(type="content_block_stop", content_block=tool_use("t1", "left_click", {"coordinate": [1, 1]}))
            raise anthropic.APIStatusError("Overloaded", response=httpx.Response(529, request=req), body=None)

    be = AnthropicBackend("claude-opus-5-5", "sys", client=FakeAnthropic([Dropping([], None)]))
    be.add_user_message("hi", None)
    ran = []
    r = be.step(get_speed("default"), threading.Event(), StreamCallbacks(on_call=ran.append))
    assert r.retryable and r.error and len(ran) == 1


def test_session_recovers_from_a_dropped_turn(executor):
    def dropped(cancel):
        return StepResult([], "", error="Claude is busy", retryable=True)

    s, be, ev = make(executor, [dropped, StepResult([click("a")], ""), StepResult([], "All done")])
    s.submit("do it")
    s.wait(5)
    assert ev.replies == ["All done"] and not ev.errors
    assert any(e[0] == "interrupt" and "connection dropped" in e[1] for e in be.log)


def test_no_step_limit_by_default(executor):
    steps = [StepResult([click(f"c{i}")], "") for i in range(250)] + [StepResult([], "Finished")]
    s, be, ev = make(executor, steps, attach_screenshots=False)
    assert s.max_steps == 0
    s.submit("long task")
    s.wait(120)  # returns as soon as it finishes; slow CI machines need the headroom for 250 steps
    assert ev.replies == ["Finished"]


def test_session_sends_attached_files_once(executor, tmp_path):
    f = tmp_path / "data.csv"
    f.write_text("a,b\n1,2")
    s, be, ev = make(executor, [StepResult([], "ok")])
    s.submit("", [str(f)])
    s.wait(5)
    notes = [e for e in be.log if e[0] == "interrupt"]
    assert len(notes) == 1 and "Attachment 1:" in notes[0][1] and str(f) in notes[0][1]
    assert executor.attachments == [str(f)]
    assert be.log[0][1] == "(See the attached files.)"


def test_settings_migration_lifts_old_step_cap(tmp_path, monkeypatch):
    from freefall import config

    monkeypatch.setattr(config, "app_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps({"max_steps": 200, "speed": "fast"}))
    s = config.Settings.load()
    assert s.max_steps == 0 and s.speed == "fast" and s.settings_version == 5
    assert s.pause_on_user_input is False
    (tmp_path / "settings.json").write_text(json.dumps({"max_steps": 300, "settings_version": 4}))
    assert config.Settings.load().max_steps == 300


def test_hotkey_moves_off_the_claude_apps_shortcut(tmp_path, monkeypatch):
    from freefall import config

    monkeypatch.setattr(config, "app_dir", lambda: tmp_path)
    assert config.Settings().hotkey_summon == "ctrl+space"
    (tmp_path / "settings.json").write_text(json.dumps({"hotkey_summon": "ctrl+alt+space", "settings_version": 4}))
    assert config.Settings.load().hotkey_summon == "ctrl+space"
    (tmp_path / "settings.json").write_text(json.dumps({"hotkey_summon": "ctrl+shift+f", "settings_version": 4}))
    assert config.Settings.load().hotkey_summon == "ctrl+shift+f"  # a shortcut the user chose stays


# ---------------------------------------------------------- capture exclusion


def test_capturer_asks_which_windows_to_leave_out():
    from freefall import winutil
    from freefall.screen import ScreenCapturer

    asked = []
    cap = ScreenCapturer(1, exclude=lambda: asked.append(1) or [123])
    with winutil.hidden_from_capture(cap.exclude()):  # a no-op off Windows
        pass
    assert asked == [1]


def test_prompt_tells_the_model_to_persist_and_leave_our_bar_alone():
    p = agent_base.system_prompt(os_name="Windows", confirm=True, auto_screenshot=True)
    assert "however many steps" in p and "Never minimize" in p and "trace_shape" in p and "draw_shape" in p
