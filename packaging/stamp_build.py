"""CI: record the build number and commit in freefall/_build.py, or write version.json.

python packaging/stamp_build.py            -> freefall/_build.py
python packaging/stamp_build.py out.json   -> version.json for the release
"""

import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

build = int(os.environ.get("GITHUB_RUN_NUMBER", "0") or 0)
commit = os.environ.get("GITHUB_SHA", "")

if len(sys.argv) > 1:
    from freefall import __version__

    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump({"version": __version__, "build": build, "commit": commit,
                   "date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f)
else:
    with open(os.path.join(ROOT, "freefall", "_build.py"), "w", encoding="utf-8") as f:
        f.write(f'# Stamped by CI (packaging/stamp_build.py).\nBUILD = {build}\nCOMMIT = "{commit}"\n')
print(f"build {build} {commit[:7]}")
