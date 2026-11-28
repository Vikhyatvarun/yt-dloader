"""Saved settings (last folder, last mode, ...)."""
from __future__ import annotations

import json
import logging
import os

from .utils import DEFAULT_TEMPLATE, user_data_dir

log = logging.getLogger(__name__)

DEFAULTS = {
    "out_dir": os.path.join(os.path.expanduser("~"), "Downloads"),
    "mode": "Video",
    "template": DEFAULT_TEMPLATE,
    "allow_playlist": False,
    "audio_format": "MP3",
    "audio_quality": "192",
}


class Config:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(user_data_dir(), "config.json")
        self.data = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        """Read the file. A missing or corrupt file just means 'use defaults'."""
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                stored = json.load(f)
            if isinstance(stored, dict):
                self.data.update({k: v for k, v in stored.items() if k in DEFAULTS})
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            log.warning("Could not read config (%s); using defaults", exc)

    def get(self, key: str):
        return self.data.get(key, DEFAULTS.get(key))

    def update(self, **values) -> None:
        self.data.update({k: v for k, v in values.items() if k in DEFAULTS})

    def save(self) -> None:
        """Write to a temp file first so a crash can't leave a half-written config."""
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Could not save config: %s", exc)
