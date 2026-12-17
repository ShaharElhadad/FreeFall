# PyInstaller spec: `pyinstaller packaging/freefall.spec --noconfirm`
# Produces dist/FreeFall/FreeFall.exe (a windowed app; no console).
import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(ROOT, "packaging", "launcher.py")],
    pathex=[ROOT],
    datas=[
        (os.path.join(ROOT, "freefall", "assets"), os.path.join("freefall", "assets")),
        (os.path.join(ROOT, "freefall", "locales"), os.path.join("freefall", "locales")),
        *collect_data_files("faster_whisper"),  # the voice-activity model
    ],
    binaries=[*collect_dynamic_libs("ctranslate2")],
    hiddenimports=[
        "freefall.agent.anthropic_backend",
        "freefall.agent.openai_backend",
        "keyring.backends.Windows",
        "win32com.client",
        "pythoncom",
        "PySide6.QtSvg",
        "comtypes.client",
        "freefall.mcp_server",
        "freefall.localstt",
        "faster_whisper",
        "ctranslate2",
    ],
    excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FreeFall",
    console=False,
    uac_admin=False,
    icon=os.path.join(ROOT, "packaging", "freefall.ico"),
)
# The same program as a console app, for MCP clients that talk to it over stdio.
mcp_exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="freefall-mcp",
    console=True,
    uac_admin=False,
    icon=os.path.join(ROOT, "packaging", "freefall.ico"),
)
coll = COLLECT(exe, mcp_exe, a.binaries, a.datas, name="FreeFall")
