import os
import sys

# The shared conftest makes Qt render offscreen for the unit tests. These tests
# need real windows (and so do the child processes they start, which inherit
# the environment): use the native Windows platform plugin.
if sys.platform == "win32":
    os.environ["QT_QPA_PLATFORM"] = "windows"
