"""Locate FFmpeg: bundled next to the app -> system PATH -> None."""
from __future__ import annotations

import os
import shutil
import sys

from .utils import exe_dir, project_root


def find_ffmpeg() -> str | None:
    exe_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    candidates = [
        os.path.join(exe_dir(), "ffmpeg", exe_name),
        os.path.join(project_root(), "ffmpeg", exe_name),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return shutil.which("ffmpeg")
