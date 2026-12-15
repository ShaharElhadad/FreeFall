# PyInstaller spec: `pyinstaller packaging/freefall.spec --noconfirm`
# Produces dist/Freefall/Freefall.exe (a windowed app; no console).
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(ROOT, "packaging", "launcher.py")],
    pathex=[ROOT],
    hiddenimports=[
        "freefall.agent.anthropic_backend",
        "freefall.agent.openai_backend",
        "keyring.backends.Windows",
        "win32com.client",
        "pythoncom",
    ],
    excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Freefall",
    console=False,
    uac_admin=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Freefall")
