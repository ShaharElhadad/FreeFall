"""Entry script for the frozen executable."""

import sys

from freefall.__main__ import main

if __name__ == "__main__":
    # A windowed exe has no console; make --version / --selftest output visible.
    if sys.stdout is None:
        import io

        sys.stdout = sys.stderr = io.StringIO()
    sys.exit(main())
