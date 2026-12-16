"""Text-only action log. Screenshots and audio are never written to disk."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Optional

from .config import app_dir


class ActionLog:
    def __init__(self, enabled: bool = True, directory: Optional[Path] = None):
        self.enabled = enabled
        self.dir = directory or (app_dir() / "logs")
        self._lock = threading.Lock()
        self._path: Optional[Path] = None

    def new_conversation(self) -> None:
        self._path = None

    def write(self, kind: str, **data) -> None:
        if not self.enabled:
            return
        with self._lock:
            if self._path is None:
                self.dir.mkdir(parents=True, exist_ok=True)
                self._path = self.dir / time.strftime("%Y-%m-%d_%H-%M-%S.jsonl")
            rec = {"t": round(time.time(), 3), "kind": kind, **data}
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
