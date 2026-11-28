"""Title-bar / taskbar icon.

CustomTkinter shows its own blue logo whenever the app doesn't set an icon.
This module picks the right file so that never happens:

  use_logo=True  -> assets/logo.ico (or logo.ico in the main folder). If it is
                    missing, a blank icon is used instead of CustomTkinter's logo.
  use_logo=False -> a fully transparent icon (nothing visible in the title bar).
"""
from __future__ import annotations

import logging
import os

from PIL import Image

from core.utils import exe_dir, resource_path, user_data_dir

log = logging.getLogger(__name__)

LOGO_NAME = "logo.ico"
ASSETS_DIR = "assets"          # folder that holds logo.ico
_ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def find_logo() -> str | None:
    """Find logo.ico. Order: next to the .exe first (swap it without rebuilding),
    then the copy bundled inside the exe. In each place, assets/ wins over the
    main folder, so both layouts work."""
    candidates = (
        os.path.join(exe_dir(), ASSETS_DIR, LOGO_NAME),
        os.path.join(exe_dir(), LOGO_NAME),
        resource_path(ASSETS_DIR, LOGO_NAME),
        resource_path(LOGO_NAME),
    )
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def blank_icon_path() -> str:
    """A transparent .ico, created once in the app's data folder."""
    path = os.path.join(user_data_dir(), "blank.ico")
    if not os.path.isfile(path):
        Image.new("RGBA", (256, 256), (0, 0, 0, 0)).save(path, format="ICO", sizes=_ICO_SIZES)
    return path


def window_icon_path(use_logo: bool) -> tuple[str, str]:
    """Return (path, note). `note` explains a fallback, or is '' when all is well."""
    if use_logo:
        logo = find_logo()
        if logo:
            return logo, ""
        return blank_icon_path(), ("logo.ico not found next to the app, so the window icon is blank. "
                                   f"Put your {LOGO_NAME} in the {ASSETS_DIR} folder next to main.py (or the .exe).")
    return blank_icon_path(), ""
