"""Turn raw yt-dlp / network exceptions into friendly, accurate messages.

The old app guessed "no internet" from words like "http" in the error text, which
matches almost every yt-dlp error. Here the real online check decides what is a
network problem, and everything else is matched on specific phrases.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

try:  # yt-dlp treats this exception specially: it aborts even playlist downloads
    from yt_dlp.utils import DownloadCancelled as _BaseCancelled
except Exception:  # pragma: no cover
    _BaseCancelled = Exception


class DownloadCancelled(_BaseCancelled):
    """Raised when the user presses Cancel."""


class ErrorKind:
    NETWORK = "network"          # we are really offline
    TRANSIENT = "transient"      # connection hiccup while online
    PRIVATE = "private"
    AGE = "age"
    BOT = "bot"
    GEO = "geo"
    COPYRIGHT = "copyright"
    UNAVAILABLE = "unavailable"
    RATE_LIMIT = "rate_limit"
    UNSUPPORTED = "unsupported"
    UPDATE = "update"
    FFMPEG = "ffmpeg"
    DISK = "disk"
    PERMISSION = "permission"
    FORMAT = "format"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class FriendlyError:
    kind: str
    title: str
    message: str
    detail: str = ""


class DownloadFailed(Exception):
    def __init__(self, error: FriendlyError):
        super().__init__(error.message)
        self.error = error


_ANSI = re.compile(r"\x1b\[[0-9;]*m")

_TRANSIENT_MARKERS = (
    "timed out", "timeout", "connection reset", "connection aborted",
    "getaddrinfo failed", "temporary failure in name resolution",
    "remote end closed connection", "incompleteread", "incomplete read",
    "network is unreachable", "connection refused", "eof occurred in violation",
)


def clean_message(exc_or_text) -> str:
    """Strip colour codes and the leading 'ERROR:' yt-dlp adds."""
    text = _ANSI.sub("", str(exc_or_text)).strip()
    return re.sub(r"^ERROR:\s*", "", text)


def classify(exc: BaseException, online: bool) -> FriendlyError:
    """Decide what went wrong. `online` must come from a real connectivity check."""
    detail = clean_message(exc)
    low = detail.lower()

    def err(kind: str, title: str, message: str) -> FriendlyError:
        return FriendlyError(kind, title, message, detail)

    if not online:
        return err(ErrorKind.NETWORK, "No internet connection",
                   "Can't reach the internet. Check your connection. "
                   "Downloads resume automatically when it comes back.")
    if "private video" in low:
        return err(ErrorKind.PRIVATE, "Private video",
                   "This video is private and can't be downloaded.")
    if "not a bot" in low:
        return err(ErrorKind.BOT, "YouTube wants verification",
                   "YouTube is asking to verify you're not a bot. Update yt-dlp "
                   "(pip install -U yt-dlp) and try again in a while.")
    if "confirm your age" in low or "age-restricted" in low or "inappropriate for some users" in low:
        return err(ErrorKind.AGE, "Age-restricted video",
                   "YouTube requires a signed-in account to watch this video, "
                   "so it can't be downloaded here.")
    if "not available in your country" in low or "geo" in low and "restrict" in low \
            or "blocked it in your country" in low:
        return err(ErrorKind.GEO, "Not available in your country",
                   "This video is blocked in your region.")
    if "copyright" in low:
        return err(ErrorKind.COPYRIGHT, "Blocked for copyright",
                   "This video was blocked on copyright grounds.")
    if any(x in low for x in ("video unavailable", "has been removed", "this video is not available",
                              "account associated with this video has been terminated")):
        return err(ErrorKind.UNAVAILABLE, "Video unavailable",
                   "This video was removed or is not available.")
    if "429" in low or "too many requests" in low:
        return err(ErrorKind.RATE_LIMIT, "Too many requests",
                   "YouTube is rate-limiting you. Wait a few minutes and try again.")
    if "unsupported url" in low or "is not a valid url" in low:
        return err(ErrorKind.UNSUPPORTED, "Unsupported link",
                   "That link isn't a video or playlist yt-dlp understands.")
    if "unable to extract" in low or "signature extraction" in low or "nsig extraction" in low:
        return err(ErrorKind.UPDATE, "yt-dlp needs an update",
                   "YouTube changed something. Run: pip install -U yt-dlp")
    if "ffmpeg" in low and ("not found" in low or "not installed" in low):
        return err(ErrorKind.FFMPEG, "FFmpeg missing",
                   "FFmpeg is needed to merge video/audio or convert to MP3. "
                   "Put ffmpeg.exe in an 'ffmpeg' folder next to the app, or install it.")
    if "no space left" in low or "errno 28" in low:
        return err(ErrorKind.DISK, "Disk is full", "There's no free space left on that drive.")
    if "permission denied" in low or "errno 13" in low:
        return err(ErrorKind.PERMISSION, "Can't write to folder",
                   "Windows denied access to that folder. Pick another save location.")
    if "requested format is not available" in low:
        return err(ErrorKind.FORMAT, "Format not available",
                   "That resolution isn't available for this video. Try 'Auto (best)'.")
    if any(m in low for m in _TRANSIENT_MARKERS):
        return err(ErrorKind.TRANSIENT, "Connection problem",
                   "The connection dropped while talking to YouTube.")
    short = detail if len(detail) <= 300 else detail[:300] + "..."
    return err(ErrorKind.UNKNOWN, "Download failed", short or "Something went wrong.")
