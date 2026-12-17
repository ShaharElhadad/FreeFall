"""Measure exactly what FreeFall costs inside Claude Code, in your own Chrome.

Runs Claude Code (`claude -p`, which reports exact usage) with and without FreeFall on
a few fixed tasks in Chrome, on each model you name, and prints a table:

    python packaging/measure_tokens.py
    python packaging/measure_tokens.py --models claude-sonnet-5-5,claude-opus-5-5

FreeFall will really use your mouse, keyboard and Chrome while it runs: leave the
computer alone until it finishes (Esc stops the agent). It uses your Claude Code
account, so the runs count toward your usage like any other prompt (a few cents on the API).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FORM = (ROOT / "tests" / "pages" / "form.html").resolve().as_uri()
WIKI = "https://en.wikipedia.org/wiki/Parachuting"

SCENARIOS = [
    # name, uses FreeFall, page to open in Chrome first, prompt
    ("baseline: Claude Code without FreeFall", False, None, "Reply with just OK."),
    ("FreeFall connected, unused", True, None, "Reply with just OK."),
    ("form in Chrome: fill 2 fields, send, read result", True, FORM,
     "Use the FreeFall tools. In the Chrome window that is open, type 'Dana' into the Name field and "
     "'Lunch tomorrow?' into the Message field, click Send, then tell me in one line what the page says "
     "under the button. Do not take screenshots."),
    ("real site in Chrome: read a Wikipedia article", True, WIKI,
     "Use the FreeFall tools. Read the Wikipedia page open in Chrome and tell me in one sentence how the "
     "article defines parachuting. Do not take screenshots."),
    ("one screenshot", True, FORM,
     "Use FreeFall's screenshot tool once and tell me in one line the title of the page in Chrome."),
]
# A desktop app, not only the browser: Notepad on Windows, TextEdit on macOS
APP = {"win32": "notepad", "darwin": "TextEdit"}.get(sys.platform)
if APP:
    SCENARIOS.append(
        ("desktop app: open, type, read back", True, None,
         f"Use the FreeFall tools. Open {APP}, type 'FreeFall was here' in the new document, then read the window "
         "and tell me in one line what the document says. Do not save it and do not take screenshots."))


def open_in_chrome(url: str) -> None:
    if sys.platform == "win32":
        for exe in (shutil.which("chrome"),
                    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                    str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe")):
            if exe and Path(exe).exists():
                subprocess.Popen([exe, "--new-window", url])
                return
        raise SystemExit("Chrome was not found")
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-na", "Google Chrome", "--args", "--new-window", url])
        return
    for exe in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if shutil.which(exe):
            subprocess.Popen([exe, "--new-window", "--force-renderer-accessibility", url])
            return
    raise SystemExit("Chrome was not found")


PAGE_TITLES = {FORM: "FreeFall test form", WIKI: "Parachuting"}


def bring_to_front(title: str) -> None:
    """A new Chrome window opened by a background script may stay behind; bring it forward."""
    if not title:
        return
    try:
        from freefall import winutil
        from freefall.mcp_server import _windows

        for hwnd, t, _proc in _windows():
            if title.lower() in t.lower():
                winutil.activate(hwnd)
                time.sleep(0.5)
                return
    except Exception:
        pass


def run(model: str, prompt: str, mcp_config: Path, cwd: Path) -> dict:
    claude = shutil.which("claude") or "claude"
    cmd = [claude, "-p", prompt, "--output-format", "json", "--model", model, "--strict-mcp-config",
           "--mcp-config", str(mcp_config), "--allowedTools", "mcp__freefall", "--max-turns", "25",
           # leave out the user's own settings (hooks, plugins), so only FreeFall is measured
           "--setting-sources", "project,local"]
    t0 = time.time()
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=900)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = {"is_error": True, "result": (r.stderr or r.stdout)[:300]}
    u = d.get("usage") or {}
    its = u.get("iterations") or []
    context = max((i.get("input_tokens", 0) + i.get("cache_read_input_tokens", 0) +
                   i.get("cache_creation_input_tokens", 0)) for i in its) if its else None
    return {
        "ok": not d.get("is_error"), "seconds": round(time.time() - t0, 1), "turns": d.get("num_turns"),
        "context": context,
        "processed": sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
        "output": u.get("output_tokens"), "cost_usd": d.get("total_cost_usd"), "answer": d.get("result") or "",
    }


def main() -> int:
    from freefall.mcp_setup import server_command

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--models", default="claude-haiku-5-5,claude-sonnet-5-5,claude-opus-5-5,claude-fable-5-2")
    ap.add_argument("--out", default="token-measurements.json")
    ap.add_argument("--only", default="", help="run only scenarios whose name contains this, e.g. desktop")
    args = ap.parse_args()

    cmd = server_command()
    tmp = Path(tempfile.mkdtemp(prefix="freefall-measure-"))
    empty, freefall = tmp / "none.json", tmp / "freefall.json"
    empty.write_text(json.dumps({"mcpServers": {}}))
    freefall.write_text(json.dumps({"mcpServers": {"freefall": {"command": cmd[0], "args": cmd[1:]}}}))

    print("FreeFall is about to use your mouse, keyboard and Chrome. Leave the computer alone until it ends.")
    if APP:
        print(f"It also opens {APP} and types a line there; close that window afterwards without saving.")
    time.sleep(3)
    rows = []
    for model in args.models.split(","):
        for name, uses, page, prompt in SCENARIOS:
            if args.only and args.only.lower() not in name.lower() and not name.startswith(("baseline", "FreeFall connected")):
                continue
            if page:
                open_in_chrome(page)
                time.sleep(4)
                bring_to_front(PAGE_TITLES.get(page, ""))
            row = {"model": model, "scenario": name, **run(model, prompt, freefall if uses else empty, tmp)}
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            Path(args.out).write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")  # kept if stopped
    Path(args.out).write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n| model | scenario | ok | seconds | steps | context | added by FreeFall | processed | output | cost $ |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for model in args.models.split(","):
        mine = [r for r in rows if r["model"] == model]
        idle = next((r["context"] for r in mine if r["scenario"].startswith("FreeFall connected")), None)
        base = next((r["context"] for r in mine if r["scenario"].startswith("baseline")), None)
        for r in mine:
            ref = base if r["scenario"].startswith("FreeFall connected") else idle
            added = "" if r["scenario"].startswith("baseline") or not (r["context"] and ref) else f"+{r['context'] - ref:,}"
            print(f"| {model} | {r['scenario']} | {'yes' if r['ok'] else 'NO'} | {r['seconds']} | {r['turns']} | "
                  f"{r['context'] or 0:,} | {added} | {r['processed']:,} | {r['output'] or 0:,} | {r['cost_usd'] or 0:.4f} |")
    print(f"\nSaved to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
