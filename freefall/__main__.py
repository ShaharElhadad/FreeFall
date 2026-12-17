"""`python -m freefall` / freefall.exe entry point."""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "mcp":  # python -m freefall mcp [--no-ui]
        from .mcp_server import main as mcp_main

        return mcp_main(sys.argv[2:])
    parser = argparse.ArgumentParser(prog="freefall", description="Voice-controlled computer use for Windows.")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument("--selftest", action="store_true",
                        help="check screen capture and input without calling any AI service")
    bench = parser.add_argument_group("benchmark")
    bench.add_argument("--benchmark", action="store_true",
                       help="run the offline speed/accuracy benchmark")
    bench.add_argument("--tasks", default="draw,type,click,form,table,windows",
                       help="comma-separated: draw,type,click,form,table,windows")
    bench.add_argument("--speed", choices=["default", "fast", "fastest"], help="override the speed setting")
    bench.add_argument("--provider", choices=["anthropic", "openai"], help="override the AI provider")
    bench.add_argument("--model", help="override the model name")
    bench.add_argument("--runs", type=int, default=1, help="repeat each task N times")
    bench.add_argument("--timeout", type=float, default=240.0, help="seconds per task")
    bench.add_argument("--scripted", action="store_true",
                       help="use a perfect scripted player instead of a model (no API key; for CI)")
    args = parser.parse_args()
    if args.benchmark:
        from .bench import TASKS, BenchConfig, run_benchmark

        tasks = [t.strip() for t in args.tasks.split(",") if t.strip()]
        bad = [t for t in tasks if t not in TASKS]
        if bad:
            parser.error(f"unknown task(s): {', '.join(bad)}")
        return run_benchmark(BenchConfig(tasks=tasks, speed=args.speed, provider=args.provider,
                                         model=args.model, runs=args.runs, timeout_s=args.timeout,
                                         scripted=args.scripted))
    if args.version:
        from . import __version__

        print(__version__)
        return 0
    if args.selftest:
        from .selftest import run_selftest

        return run_selftest()
    from .app import run

    return run()


if __name__ == "__main__":
    sys.exit(main())
