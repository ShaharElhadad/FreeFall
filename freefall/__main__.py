"""`python -m freefall` / freefall.exe entry point."""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(prog="freefall", description="Voice-controlled computer use for Windows.")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument("--selftest", action="store_true",
                        help="check screen capture and input without calling any AI service")
    args = parser.parse_args()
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
