# Third-party software

FreeFall itself is licensed under the GNU AGPL-3.0 (see `LICENSE`). The Windows app bundles these
components, each under its own license:

| Component | License |
| --- | --- |
| Qt for Python (PySide6, Shiboken6) and Qt | LGPL-3.0 (the Qt libraries are separate files in the app folder and can be replaced) |
| Heebo font | SIL Open Font License 1.1 (`freefall/assets/fonts/OFL.txt`) |
| Python | PSF License |
| mss | MIT |
| Pillow | MIT-CMU (HPND) |
| NumPy | BSD-3-Clause |
| httpx, httpcore | BSD-3-Clause |
| MCP Python SDK (mcp) | MIT |
| Pydantic | MIT |
| anthropic, openai SDKs | MIT / Apache-2.0 |
| sounddevice, PortAudio | MIT |
| keyring | MIT |
| comtypes | MIT |
| pywin32 | PSF License |
| PyInstaller bootloader | GPL-2.0 with a bootloader exception (permits any license for the bundled app) |
| Inno Setup (installer) | Inno Setup License |

Optional: faster-whisper (MIT) and its models, when the user installs local speech recognition.
