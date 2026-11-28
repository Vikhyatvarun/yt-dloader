"""Saves every line of the on-screen Activity log to a text file next to the app.

- File lives next to YTDLoader.exe (or next to main.py when run from source).
- If that folder isn't writable (e.g. the exe is in Program Files), it falls back
  to %APPDATA%\\YTDLoader so logging still works.
- Each line has a full date and time. Multi-line messages are indented.
- When the file passes ~2 MB it is renamed to <name>.old (one backup is kept),
  so it can never grow forever.
"""
from __future__ import annotations

import logging
import os
import threading
import time

from .utils import exe_dir, user_data_dir

log = logging.getLogger(__name__)

MAX_BYTES = 2_000_000
_STAMP = "%Y-%m-%d %H:%M:%S"


class ActivityLog:
    def __init__(self, filename: str, enabled: bool = True, folder: str | None = None):
        self.enabled = enabled
        self.path: str | None = None
        self.fell_back = False            # True if we could not write next to the app
        self._lock = threading.Lock()
        if not enabled:
            return

        preferred = folder or exe_dir()
        if self._usable(preferred, filename):
            return
        if self._usable(user_data_dir(), filename):
            self.fell_back = True
            return
        log.warning("Could not create an activity log file anywhere")

    def _usable(self, folder: str, filename: str) -> bool:
        path = os.path.join(folder, filename)
        try:
            os.makedirs(folder, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n===== Session started {time.strftime(_STAMP)} =====\n")
        except OSError:
            return False
        self.path = path
        return True

    def write(self, text: str) -> None:
        """Append one line. Never raises: a logging problem must not break the app."""
        if not self.path:
            return
        line = f"[{time.strftime(_STAMP)}] {text}".replace("\n", "\n    ") + "\n"
        try:
            with self._lock:
                self._rotate_if_needed()
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line)
        except OSError as exc:
            log.warning("Could not write to activity log: %s", exc)

    def _rotate_if_needed(self) -> None:
        try:
            if os.path.getsize(self.path) > MAX_BYTES:
                os.replace(self.path, self.path + ".old")
        except OSError:
            pass
