"""All yt-dlp work lives here. No UI imports, so it can be tested on its own."""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from yt_dlp import YoutubeDL

from .errors import (DownloadCancelled, DownloadFailed, ErrorKind, classify,
                     clean_message)
from .utils import human_size, is_online

log = logging.getLogger(__name__)

AUTO_LABEL = "Auto (best)"
MAX_TRANSIENT_RETRIES = 3

_PP_MESSAGES = {
    "Merger": "Merging video and audio...",
    "ExtractAudio": "Converting audio...",
    "FFmpegExtractAudio": "Converting audio...",
    "VideoConvertor": "Converting video...",
}


def _noop(*_args, **_kwargs):
    return None


@dataclass
class Callbacks:
    """Functions the UI hands in. They are called from the worker thread."""
    log: Callable[[str], None] = _noop
    status: Callable[[str], None] = _noop
    progress: Callable[[dict], None] = _noop


@dataclass
class DownloadOptions:
    url: str
    outdir: str
    template: str
    audio_only: bool = False
    height: Optional[int] = None          # None = best available
    audio_format: str = "mp3"             # mp3 | m4a
    audio_quality: str = "192"            # kbps
    allow_playlist: bool = False


@dataclass
class VideoInfo:
    title: str
    uploader: str
    duration: Optional[float]
    thumbnail: Optional[str]
    is_playlist: bool = False
    count: int = 1
    # (label, height) pairs. height None means "best".
    options: list = field(default_factory=lambda: [(AUTO_LABEL, None)])


def build_format(audio_only: bool, height: Optional[int], has_ffmpeg: bool) -> str:
    """yt-dlp format string.

    With FFmpeg we can merge the best video and audio streams. Without it we must
    pick a single pre-merged file, otherwise yt-dlp fails at the merge step.
    The height fallbacks fix the old bug where a missing resolution silently
    ignored the user's choice.
    """
    if audio_only:
        return "ba/b" if has_ffmpeg else "ba[ext=m4a]/ba/b"
    if has_ffmpeg:
        if height:
            return f"bv*[height<={height}]+ba/b[height<={height}]/bv*+ba/b"
        return "bv*+ba/b"
    if height:
        return f"b[height<={height}]/b"
    return "b"


class _YdlLogger:
    """Forwards yt-dlp messages to the UI log and remembers errors."""

    def __init__(self, on_log: Callable[[str], None]):
        self._on_log = on_log
        self.errors: list[str] = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        self._on_log(f"Warning: {clean_message(msg)}")

    def error(self, msg):
        text = clean_message(msg)
        self.errors.append(text)
        self._on_log(f"Error: {text}")


def _pick_thumbnail(data: dict) -> Optional[str]:
    if data.get("thumbnail"):
        return data["thumbnail"]
    thumbs = [t for t in (data.get("thumbnails") or []) if t.get("url")]
    return thumbs[-1]["url"] if thumbs else None


def _collect_paths(info) -> list[str]:
    paths: list[str] = []

    def visit(item):
        if not item:
            return
        if item.get("entries"):
            for entry in item["entries"]:
                visit(entry)
            return
        for rd in item.get("requested_downloads") or []:
            path = rd.get("filepath") or rd.get("_filename")
            if path:
                paths.append(path)

    visit(info)
    return paths


class Downloader:
    def __init__(self, ffmpeg_path: Optional[str]):
        self.ffmpeg = ffmpeg_path

    # ------------------------------------------------------------ fetch
    def fetch_info(self, url: str, allow_playlist: bool) -> VideoInfo:
        """Read title/thumbnail/available resolutions without downloading."""
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": not allow_playlist,
            "extract_flat": "in_playlist",   # fast: don't resolve every playlist entry
            "skip_download": True,
            "socket_timeout": 15,
        }
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if not info:
            raise ValueError("No information returned for this link.")

        uploader = info.get("uploader") or info.get("channel") or "Unknown"

        if info.get("_type") == "playlist":
            entries = list(info.get("entries") or [])
            first = entries[0] if entries else {}
            return VideoInfo(
                title=info.get("title") or "Playlist",
                uploader=uploader,
                duration=None,
                thumbnail=_pick_thumbnail(info) or _pick_thumbnail(first or {}),
                is_playlist=True,
                count=info.get("playlist_count") or len(entries),
            )

        best_audio = None
        by_height: dict[int, tuple[float, dict]] = {}
        for f in info.get("formats") or []:
            has_video = f.get("vcodec") not in (None, "none")
            has_audio = f.get("acodec") not in (None, "none")
            if has_audio and not has_video:
                if best_audio is None or (f.get("abr") or 0) > (best_audio.get("abr") or 0):
                    best_audio = f
            if has_video and isinstance(f.get("height"), int):
                score = (f.get("tbr") or 0) + (f.get("width") or 0) / 1000.0
                current = by_height.get(f["height"])
                if current is None or score > current[0]:
                    by_height[f["height"]] = (score, f)

        audio_size = 0
        if best_audio:
            audio_size = best_audio.get("filesize") or best_audio.get("filesize_approx") or 0

        options = [(AUTO_LABEL, None)]
        for height in sorted(by_height, reverse=True):
            fmt = by_height[height][1]
            video_size = fmt.get("filesize") or fmt.get("filesize_approx") or 0
            label = f"{height}p"
            if video_size:
                label += f"  (~{human_size(video_size + audio_size)})"
            options.append((label, height))

        return VideoInfo(
            title=info.get("title") or "Unknown",
            uploader=uploader,
            duration=info.get("duration"),
            thumbnail=_pick_thumbnail(info),
            options=options,
        )

    # --------------------------------------------------------- download
    def download(self, opts: DownloadOptions, cb: Callbacks,
                 cancel: threading.Event) -> tuple[list[str], list[str]]:
        """Download and return (saved_paths, error_messages).

        - Pressing Cancel raises DownloadCancelled.
        - If the internet drops, waits and then resumes automatically (yt-dlp
          continues from the .part file and skips finished files).
        - Anything else is raised as DownloadFailed with a friendly message.
        """
        transient_attempts = 0
        while True:
            ydl_opts, ylog = self._build_opts(opts, cb, cancel)
            info = None
            try:
                with YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(opts.url, download=True)
            except DownloadCancelled:
                raise
            except Exception as exc:
                if cancel.is_set():
                    raise DownloadCancelled() from exc
                err = classify(exc, is_online())
                if err.kind == ErrorKind.NETWORK:
                    self._wait_for_internet(cb, cancel)
                    continue
                if err.kind == ErrorKind.TRANSIENT and transient_attempts < MAX_TRANSIENT_RETRIES:
                    transient_attempts += 1
                    cb.log(f"Connection hiccup, retrying ({transient_attempts}/{MAX_TRANSIENT_RETRIES})...")
                    self._sleep(2 * transient_attempts, cancel)
                    continue
                log.error("Download failed: %s", err.detail)
                raise DownloadFailed(err) from exc

            if cancel.is_set():
                raise DownloadCancelled()

            # Playlists skip broken videos (ignoreerrors). If the skips look like a
            # network problem, wait and run again; finished files are skipped.
            if ylog.errors and opts.allow_playlist:
                if not is_online():
                    self._wait_for_internet(cb, cancel)
                    continue
                if transient_attempts < MAX_TRANSIENT_RETRIES and any(
                        classify(Exception(m), True).kind == ErrorKind.TRANSIENT for m in ylog.errors):
                    transient_attempts += 1
                    cb.log(f"Some videos failed on a connection error, retrying ({transient_attempts}/{MAX_TRANSIENT_RETRIES})...")
                    self._sleep(2 * transient_attempts, cancel)
                    continue
            return _collect_paths(info), ylog.errors

    # ---------------------------------------------------------- helpers
    def _build_opts(self, opts: DownloadOptions, cb: Callbacks, cancel: threading.Event):
        has_ffmpeg = bool(self.ffmpeg)
        ylog = _YdlLogger(cb.log)
        last_emit = 0.0

        def progress_hook(d: dict):
            nonlocal last_emit
            if cancel.is_set():
                raise DownloadCancelled()
            status = d.get("status")
            if status == "downloading":
                now = time.monotonic()
                if now - last_emit < 0.1:      # don't flood the UI
                    return
                last_emit = now
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                info = d.get("info_dict") or {}
                vcodec, acodec = info.get("vcodec"), info.get("acodec")
                if vcodec not in (None, "none"):
                    stage = "Downloading video"
                elif acodec not in (None, "none"):
                    stage = "Downloading audio"
                else:
                    stage = "Downloading"
                cb.progress({
                    "pct": min(1.0, downloaded / total) if total else None,
                    "downloaded": downloaded,
                    "speed": d.get("speed"),
                    "eta": d.get("eta"),
                    "stage": stage,
                    "index": info.get("playlist_index"),
                    "count": info.get("n_entries") or info.get("playlist_count"),
                })
            elif status == "finished":
                cb.log("Download finished, processing...")

        def pp_hook(d: dict):
            if d.get("status") == "started":
                text = _PP_MESSAGES.get(d.get("postprocessor", ""))
                if text:
                    cb.progress({"pct": None, "text": text})

        ydl_opts = {
            "format": build_format(opts.audio_only, opts.height, has_ffmpeg),
            "outtmpl": os.path.join(opts.outdir, opts.template),
            "noplaylist": not opts.allow_playlist,
            "quiet": True,
            "noprogress": True,
            "logger": ylog,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [pp_hook],
            "retries": 5,
            "fragment_retries": 10,
            "socket_timeout": 20,
            "windowsfilenames": True,
            "trim_file_name": 150,
        }
        if self.ffmpeg:
            ydl_opts["ffmpeg_location"] = self.ffmpeg
        if opts.allow_playlist:
            ydl_opts["ignoreerrors"] = "only_download"   # skip private/removed videos

        if opts.audio_only:
            if has_ffmpeg:
                ydl_opts["postprocessors"] = [
                    {"key": "FFmpegExtractAudio",
                     "preferredcodec": opts.audio_format.lower(),
                     "preferredquality": opts.audio_quality},
                    {"key": "FFmpegMetadata"},
                ]
        else:
            if has_ffmpeg:
                ydl_opts["merge_output_format"] = "mp4"
                ydl_opts["postprocessors"] = [{"key": "FFmpegMetadata"}]
        return ydl_opts, ylog

    def _wait_for_internet(self, cb: Callbacks, cancel: threading.Event) -> None:
        cb.status("No internet. Waiting to resume...")
        cb.log("Internet connection lost. Waiting; the download resumes by itself when it's back.")
        while not cancel.is_set():
            if is_online():
                cb.log("Internet is back. Resuming...")
                return
            cancel.wait(3)
        raise DownloadCancelled()

    @staticmethod
    def _sleep(seconds: float, cancel: threading.Event) -> None:
        if cancel.wait(seconds):
            raise DownloadCancelled()
