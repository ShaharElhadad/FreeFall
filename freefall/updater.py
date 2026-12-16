"""Updates: check GitHub for a newer build and install it.

* Installed app (Freefall.exe): the "latest" GitHub release carries
  version.json (version, build number, commit) and Freefall-Setup.exe. A newer
  build is downloaded and its installer run silently; it closes Freefall,
  updates it in place and starts it again.
* Running from a git checkout: `git pull` (with the user's own git login).

A private repository needs a GitHub token (read access to contents) for the
installed app; it is kept in Windows Credential Manager like the other keys.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Callable, Optional

import httpx

from . import __version__
from ._build import BUILD, COMMIT

REPO = "ShaharElhadad/skydive-windows"
API = "https://api.github.com"
SETUP_ASSET = "Freefall-Setup.exe"
VERSION_ASSET = "version.json"


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    version: str
    build: int
    commit: str
    setup_url: str = ""  # API url of the installer asset
    size: int = 0

    def label(self) -> str:
        return f"{self.version} (build {self.build})"


def current_label() -> str:
    return f"{__version__} (build {BUILD})" if BUILD else f"{__version__} (source)"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def source_dir() -> Optional[str]:
    """The git checkout Freefall runs from, if any."""
    here = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    return here if os.path.isdir(os.path.join(here, ".git")) else None


def _client(token: Optional[str], transport=None) -> httpx.Client:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "freefall-updater",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(headers=headers, timeout=30, follow_redirects=True, transport=transport)


def check(token: Optional[str] = None, transport=None, current_build: int = BUILD) -> Optional[UpdateInfo]:
    """The newer release, or None when this build is the latest."""
    with _client(token, transport) as c:
        r = c.get(f"{API}/repos/{REPO}/releases/latest")
        if r.status_code in (401, 403, 404):
            if not token:
                raise UpdateError("private")  # the repository needs a GitHub token
            raise UpdateError(f"GitHub refused the token ({r.status_code})")
        if r.status_code != 200:
            raise UpdateError(f"GitHub answered {r.status_code}")
        assets = {a.get("name"): a for a in r.json().get("assets", [])}
        if VERSION_ASSET not in assets or SETUP_ASSET not in assets:
            raise UpdateError("the latest release has no installer yet")
        v = c.get(assets[VERSION_ASSET]["url"], headers={"Accept": "application/octet-stream"})
        if v.status_code != 200:
            raise UpdateError(f"could not read the release version ({v.status_code})")
        data = json.loads(v.content.decode("utf-8"))
        setup = assets[SETUP_ASSET]
        info = UpdateInfo(str(data.get("version", "")), int(data.get("build", 0)), str(data.get("commit", "")),
                          setup.get("url", ""), int(setup.get("size", 0)))
    if info.build > current_build or (current_build == 0 and info.commit and info.commit != COMMIT):
        return info
    return None


def download(info: UpdateInfo, token: Optional[str] = None, transport=None,
             progress: Callable[[float], None] = lambda f: None, folder: Optional[str] = None) -> str:
    folder = folder or os.path.join(tempfile.gettempdir(), "Freefall-update")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"Freefall-Setup-{info.build}.exe")
    with _client(token, transport) as c:
        with c.stream("GET", info.setup_url, headers={"Accept": "application/octet-stream"}) as r:
            if r.status_code != 200:
                raise UpdateError(f"download failed ({r.status_code})")
            total = int(r.headers.get("content-length") or info.size or 0)
            done = 0
            with open(path + ".part", "wb") as f:
                for chunk in r.iter_bytes(1 << 16):
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        progress(done / total)
    if info.size and os.path.getsize(path + ".part") != info.size:
        raise UpdateError("the download was incomplete")
    os.replace(path + ".part", path)
    return path


def install(setup_path: str) -> None:
    """Start the installer silently; it closes Freefall, updates it and restarts it."""
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([setup_path, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                     close_fds=True, creationflags=flags if sys.platform == "win32" else 0)


# ------------------------------------------------------------ git checkout


def _git(args: list[str], cwd: str) -> subprocess.CompletedProcess:
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=120,
                          creationflags=flags)


def source_behind(repo: str) -> int:
    """How many commits the checkout is behind its upstream (after a fetch)."""
    f = _git(["fetch", "--quiet"], repo)
    if f.returncode != 0:
        raise UpdateError((f.stderr or f.stdout).strip() or "git fetch failed")
    r = _git(["rev-list", "--count", "HEAD..@{u}"], repo)
    if r.returncode != 0:
        raise UpdateError((r.stderr or r.stdout).strip() or "no upstream branch")
    return int(r.stdout.strip() or 0)


def source_update(repo: str) -> str:
    r = _git(["pull", "--ff-only"], repo)
    if r.returncode != 0:
        raise UpdateError((r.stderr or r.stdout).strip() or "git pull failed")
    out = r.stdout.strip()
    if "pyproject.toml" in out:  # dependencies may have changed
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-e", repo], timeout=600)
    return out
