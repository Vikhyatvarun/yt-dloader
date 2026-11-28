"""Write errors to a log file so bugs can be diagnosed after the fact."""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

from .utils import user_data_dir


def setup_logging() -> str:
    """Create %APPDATA%/YTDLoader/app.log (rotating, max ~1.5 MB). Returns its path."""
    path = os.path.join(user_data_dir(), "app.log")
    handler = RotatingFileHandler(path, maxBytes=512_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    return path
