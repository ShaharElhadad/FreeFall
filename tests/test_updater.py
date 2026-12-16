"""Updater: GitHub release check and download (mocked), and git checkout updates (real git)."""

import json
import os
import shutil
import subprocess

import httpx
import pytest

from freefall import updater

SETUP = b"MZ fake installer" * 100


def github(version_build=57, private=False, with_assets=True, token_ok=True):
    def handler(req: httpx.Request):
        auth = req.headers.get("authorization")
        if private and not (auth and token_ok):
            return httpx.Response(404, json={"message": "Not Found"})
        if req.url.path.endswith("/releases/latest"):
            assets = [
                {"name": "version.json", "url": "https://api.github.com/assets/1", "size": 80},
                {"name": "Freefall-Setup.exe", "url": "https://api.github.com/assets/2", "size": len(SETUP)},
            ] if with_assets else []
            return httpx.Response(200, json={"tag_name": "latest", "assets": assets})
        if req.url.path == "/assets/1":
            assert req.headers["accept"] == "application/octet-stream"
            return httpx.Response(200, content=json.dumps({"version": "0.3.0", "build": version_build,
                                                           "commit": "abc"}).encode())
        if req.url.path == "/assets/2":  # GitHub redirects asset downloads to storage
            return httpx.Response(302, headers={"location": "https://objects.example.com/setup.exe"})
        if req.url.host == "objects.example.com":
            assert "authorization" not in req.headers  # the token never leaves GitHub
            return httpx.Response(200, content=SETUP, headers={"content-length": str(len(SETUP))})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_newer_build_is_offered_and_downloaded(tmp_path):
    info = updater.check(transport=github(57), current_build=50)
    assert info is not None and info.build == 57 and info.label() == "0.3.0 (build 57)"
    seen = []
    path = updater.download(info, token="t", transport=github(57), progress=seen.append, folder=str(tmp_path))
    assert open(path, "rb").read() == SETUP and seen[-1] == 1.0
    assert os.path.basename(path) == "Freefall-Setup-57.exe"


def test_same_or_older_build_is_up_to_date():
    assert updater.check(transport=github(57), current_build=57) is None
    assert updater.check(transport=github(40), current_build=57) is None


def test_private_repository_needs_a_token():
    with pytest.raises(updater.UpdateError, match="private"):
        updater.check(transport=github(private=True), current_build=1)
    assert updater.check(token="ghp_x", transport=github(60, private=True), current_build=1).build == 60
    with pytest.raises(updater.UpdateError, match="refused"):
        updater.check(token="bad", transport=github(private=True, token_ok=False), current_build=1)


def test_release_without_installer():
    with pytest.raises(updater.UpdateError, match="no installer"):
        updater.check(transport=github(with_assets=False), current_build=1)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_checkout_update(tmp_path):
    def git(*args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                       check=True, capture_output=True)

    origin = tmp_path / "origin.git"
    git("init", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    a = tmp_path / "a"
    git("clone", str(origin), str(a), cwd=tmp_path)
    (a / "f.txt").write_text("1")
    git("add", ".", cwd=a)
    git("commit", "-m", "one", cwd=a)
    git("push", "-u", "origin", "HEAD:main", cwd=a)
    b = tmp_path / "b"
    git("clone", str(origin), str(b), cwd=tmp_path)
    assert updater.source_behind(str(b)) == 0
    (a / "f.txt").write_text("2")
    git("commit", "-am", "two", cwd=a)
    git("push", cwd=a)
    assert updater.source_behind(str(b)) == 1
    updater.source_update(str(b))
    assert (b / "f.txt").read_text() == "2" and updater.source_behind(str(b)) == 0


def test_labels():
    assert "source" in updater.current_label() or "build" in updater.current_label()
