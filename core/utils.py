"""Small helpers with no UI dependencies."""
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys

DEFAULT_TEMPLATE = "%(title)s.%(ext)s"
_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)


def human_size(num_bytes) -> str:
    """1536 -> '1.5 KB'. Returns 'Unknown' for bad input."""
    try:
        n = float(num_bytes)
    except (TypeError, ValueError):
        return "Unknown"
    if n <= 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def format_seconds(seconds) -> str | None:
    """125 -> '2:05', 3725 -> '1:02:05'. None if the value is not a number."""
    try:
        s = int(float(seconds))
    except (TypeError, ValueError):
        return None
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def looks_like_url(text: str) -> bool:
    return bool(_URL_RE.match((text or "").strip()))


def normalize_template(template: str) -> str:
    """Make a user-typed filename template safe.

    - empty -> default
    - no drive letters / leading slashes / '..' (so files stay inside the chosen folder)
    - always ends with the extension placeholder
    """
    t = (template or "").strip().replace("..", "")
    _drive, t = os.path.splitdrive(t)
    t = t.lstrip("/\\")
    if not t:
        t = DEFAULT_TEMPLATE
    if "%(ext)s" not in t:
        t += ".%(ext)s"
    return t


# ---------------------------------------------------------------- paths

def project_root() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def exe_dir() -> str:
    """Folder that contains the .exe (when frozen) or the project (when not)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return project_root()


def resource_path(*parts: str) -> str:
    return os.path.join(project_root(), *parts)


def user_data_dir() -> str:
    """Writable per-user folder for config and logs (works even if the exe is in Program Files)."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    path = os.path.join(base, "YTDLoader")
    os.makedirs(path, exist_ok=True)
    return path


def open_folder(folder: str, select_file: str | None = None) -> bool:
    """Open a folder in the file manager (and highlight a file on Windows)."""
    try:
        if sys.platform == "win32":
            if select_file and os.path.exists(select_file):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(select_file)])
            else:
                os.startfile(folder)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- network

_ONLINE_TARGETS = (("www.youtube.com", 443), ("1.1.1.1", 443), ("8.8.8.8", 53))


def is_online(timeout: float = 2.0) -> bool:
    """True if we can open a TCP connection to YouTube or a public DNS server.

    Tries several targets, so one blocked/slow site can't cause a false 'offline'.
    Always call this from a background thread, never from the UI thread.
    """
    for host, port in _ONLINE_TARGETS:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False
