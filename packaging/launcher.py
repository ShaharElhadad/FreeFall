"""Entry script for the frozen executable."""

import sys

from freefall.__main__ import main

if __name__ == "__main__":
    import os

    if os.path.basename(sys.executable).lower().startswith("freefall-mcp"):
        # the console build used by MCP clients (stdio)
        from freefall.mcp_server import main as mcp_main

        sys.exit(mcp_main(sys.argv[1:]))
    # A windowed exe has no console; make --version / --selftest output visible.
    if sys.stdout is None:
        import io

        sys.stdout = sys.stderr = io.StringIO()
    sys.exit(main())
