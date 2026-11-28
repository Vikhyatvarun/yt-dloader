"""Main window (original YTDLoader look). Talks to core.downloader through a
thread-safe event queue, so the UI never freezes."""
from __future__ import annotations

import io
import logging
import os
import queue
import shutil
import sys
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageOps

from core.activity_log import ActivityLog
from core.config import Config
from core.downloader import (AUTO_LABEL, Callbacks, DownloadOptions, Downloader,
                             VideoInfo)
from core.errors import (DownloadCancelled, DownloadFailed, ErrorKind,
                         FriendlyError, classify)
from core.ffmpeg import find_ffmpeg
from core.utils import (format_seconds, human_size, is_online, looks_like_url,
                        normalize_template, open_folder)
from ui import theme
from ui.icon import window_icon_path
from ui.widgets import Spinner

try:
    import winsound
except ImportError:  # not on Windows
    winsound = None

log = logging.getLogger(__name__)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")

APP_TITLE = "YT DLoader - YouTube Video and Audio Downloader"
REPORT_URL = "https://vikhyatvarun.github.io/yt-dloader/"

# ======================= EASY TO ADJUST =======================
LEFT_WEIGHT, RIGHT_WEIGHT = 5, 4     # width split: Download panel | preview+log panel
THUMB_SIZE = (420, 236)              # thumbnail in pixels (keep 16:9). Bigger = more priority
LOG_FONT = ("Consolas", 9)          # log text font and size
LOG_TIME_FORMAT = "%H:%M:%S"         # log timestamp, e.g. [10:52:54]
USE_LOGO = True                      # True = show logo.ico in the title bar/taskbar, False = no logo
SAVE_LOG_FILE = True                 # True = save every log line to a text file next to the app
LOG_FILE_NAME = "YTDLoader_log.txt"  # name of that file
# ==============================================================

# Audio choices shown in the same drop-down that lists resolutions for video.
AUDIO_CHOICES = [
    ("MP3 - 192 kbps", "mp3", "192"),
    ("MP3 - 320 kbps", "mp3", "320"),
    ("MP3 - 128 kbps", "mp3", "128"),
    ("M4A - 192 kbps", "m4a", "192"),
]
AUDIO_BY_LABEL = {label: (fmt, q) for label, fmt, q in AUDIO_CHOICES}


def _load_thumbnail(url: str | None):
    """Download and crop a thumbnail to 16:9. Runs in a worker thread."""
    if not url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = resp.read()
        img = Image.open(io.BytesIO(data)).convert("RGB")
        return ImageOps.fit(img, (THUMB_SIZE[0] * 2, THUMB_SIZE[1] * 2), Image.Resampling.LANCZOS)
    except Exception as exc:
        log.info("Thumbnail failed: %s", exc)
        return None


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg = Config()
        self.downloader = Downloader(find_ffmpeg())
        self.activity_log = ActivityLog(LOG_FILE_NAME, enabled=SAVE_LOG_FILE)

        self.events: queue.Queue = queue.Queue()
        self._cancel = threading.Event()
        self._downloading = False
        self._fetch_token = 0
        self._last_fetch_url = ""
        self._last_info: VideoInfo | None = None
        self._height_by_label: dict[str, int | None] = {AUTO_LABEL: None}
        self._video_labels = [AUTO_LABEL]
        self._video_selected = AUTO_LABEL
        self._audio_selected = AUDIO_CHOICES[0][0]
        self._shown_mode = "Video"
        self._indeterminate = False
        self._last_paths: list[str] = []

        self.title("YT DLoader by vikhyatvarun")
        self.geometry("1100x650")
        self.resizable(False, False)

        self._build_ui()
        self._apply_settings()
        self._set_icon(announce=True)        # must happen before the loop starts: CustomTkinter
                                             # installs its own logo ~200 ms later unless we did
        if SAVE_LOG_FILE:
            if not self.activity_log.path:
                self._append_log("Could not create a log file, so the log is not being saved.")
            elif self.activity_log.fell_back:
                self._append_log(f"Can't write next to the app, so the log file is here: {self.activity_log.path}")

        self.after(50, self._center_window)
        self.after(150, self._apply_title_bar)
        self.after(400, self._set_icon)      # safety net, in case something reset it
        self.after(600, self._warn_if_no_ffmpeg)
        self.after(100, self._poll_events)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ================================================================ UI
    def _add_divider(self, parent, row):
        ctk.CTkFrame(parent, height=2, fg_color=theme.DIVIDER
                     ).grid(row=row, column=0, sticky="ew", padx=12, pady=(10, 10))

    def _build_ui(self):
        pad = 12

        # ---- header
        header = ctk.CTkFrame(self, corner_radius=0, fg_color=theme.HEADER_BG)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text=APP_TITLE, font=ctk.CTkFont(size=18, weight="bold"),
                     text_color="white").grid(row=0, column=0, sticky="w", padx=(pad, 8), pady=12)

        # report_link = ctk.CTkLabel(header, text="Report a problem", text_color=theme.LINK,
        #                            font=ctk.CTkFont(size=12, underline=True), cursor="hand2")
        # report_link.grid(row=0, column=2, sticky="e", padx=(0, pad), pady=12)
        # report_link.bind("<Button-1>", lambda _e: webbrowser.open(REPORT_URL))
        # report_link.bind("<Enter>", lambda _e: report_link.configure(text_color=theme.LINK_HOVER))
        # report_link.bind("<Leave>", lambda _e: report_link.configure(text_color=theme.LINK))

        # ---- two panels
        main_left = ctk.CTkFrame(self, corner_radius=8)
        main_left.grid(row=1, column=0, sticky="nsew", padx=(pad, 6), pady=pad)
        main_left.grid_columnconfigure(0, weight=1)

        main_right = ctk.CTkFrame(self, corner_radius=8)
        main_right.grid(row=1, column=1, sticky="nsew", padx=(6, pad), pady=pad)
        main_right.grid_columnconfigure(0, weight=1)

        self.grid_columnconfigure(0, weight=LEFT_WEIGHT, uniform="panels")   # fixed split, no jumping
        self.grid_columnconfigure(1, weight=RIGHT_WEIGHT, uniform="panels")
        self.grid_rowconfigure(1, weight=1)

        self._build_left(main_left)
        self._build_right(main_right)

    def _build_left(self, main_left):
        row = 0

        heading = ctk.CTkFrame(main_left, fg_color="transparent")
        heading.grid(row=row, column=0, sticky="ew", padx=12, pady=(12, 4))
        ctk.CTkLabel(heading, text="Download", font=ctk.CTkFont(size=20, weight="bold"),
                     text_color="white").grid(row=0, column=0, sticky="w")
        row += 1
        self._add_divider(main_left, row); row += 1

        # ---- URL
        url_frame = ctk.CTkFrame(main_left, fg_color="transparent")
        url_frame.grid(row=row, column=0, sticky="ew", padx=12, pady=(5, 8)); row += 1
        url_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(url_frame, text="Video Link:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.url_var = tk.StringVar()
        self.url_entry = ctk.CTkEntry(url_frame, textvariable=self.url_var,
                                      placeholder_text="Paste YouTube link here")
        self.url_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkButton(url_frame, text="Paste", width=30, fg_color=theme.ACCENT,
                      hover_color=theme.ACCENT_HOVER, command=self._paste_and_fetch
                      ).grid(row=1, column=1, padx=(0, 0))
        ctk.CTkButton(url_frame, text="Fetch", width=30, fg_color=theme.BLUE,
                      hover_color=theme.BLUE_HOVER, command=lambda: self._fetch_from_entry(force=True)
                      ).grid(row=1, column=2, padx=(6, 0))
        self.url_entry.bind("<Return>", lambda _e: self._fetch_from_entry(force=True))
        self.url_entry.bind("<<Paste>>", lambda _e: self.after(150, self._fetch_from_entry))
        self._add_divider(main_left, row); row += 1

        # ---- format + resolution
        format_frame = ctk.CTkFrame(main_left, fg_color="transparent")
        format_frame.grid(row=row, column=0, sticky="ew", padx=12, pady=(6, 8)); row += 1
        format_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(format_frame, text="Format:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.format_var = tk.StringVar(value="Video")
        mode_frame = ctk.CTkFrame(format_frame, fg_color="transparent")
        mode_frame.grid(row=0, column=1, sticky="w")
        for col, value in enumerate(("Video", "Audio")):
            ctk.CTkRadioButton(mode_frame, text=value, variable=self.format_var, value=value,
                               fg_color=theme.BLUE, hover_color=theme.BLUE_HOVER,
                               command=self._on_mode_change
                               ).grid(row=0, column=col, padx=(0, 8))
        self.playlist_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(mode_frame, text="Playlist", variable=self.playlist_var, width=20,
                        checkbox_width=20, checkbox_height=20,
                        fg_color=theme.BLUE, hover_color=theme.BLUE_HOVER
                        ).grid(row=0, column=2, padx=(14, 0))

        self.res_lbl = ctk.CTkLabel(format_frame, text="Resolution:")
        self.res_lbl.grid(row=1, column=0, sticky="w", pady=(8, 0), padx=(0, 8))
        res_row = ctk.CTkFrame(format_frame, fg_color="transparent")
        res_row.grid(row=1, column=1, sticky="w", pady=(8, 0))
        self.res_var = tk.StringVar(value=AUTO_LABEL)
        self.res_menu = ctk.CTkOptionMenu(res_row, values=[AUTO_LABEL], variable=self.res_var)
        self.res_menu.grid(row=0, column=0)
        self.fetch_spinner = Spinner(res_row)
        self.fetch_spinner.grid(row=0, column=1, padx=(8, 0))
        self._add_divider(main_left, row); row += 1

        # ---- filename template
        fname_frame = ctk.CTkFrame(main_left, fg_color="transparent")
        fname_frame.grid(row=row, column=0, sticky="ew", padx=12, pady=(6, 8)); row += 1
        fname_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(fname_frame, text="Filename Template:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.fname_entry = ctk.CTkEntry(fname_frame)
        self.fname_entry.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self._add_divider(main_left, row); row += 1

        # ---- save to
        out_frame = ctk.CTkFrame(main_left, fg_color="transparent")
        out_frame.grid(row=row, column=0, sticky="ew", padx=12, pady=(6, 8)); row += 1
        out_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(out_frame, text="Save To:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.out_dir_var = tk.StringVar()
        ctk.CTkEntry(out_frame, textvariable=self.out_dir_var
                     ).grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(6, 0))
        ctk.CTkButton(out_frame, text="Browse", width=90, command=self._choose_folder,
                      fg_color=theme.BLUE, hover_color=theme.BLUE_HOVER
                      ).grid(row=1, column=1, sticky="e", padx=(4, 0), pady=(6, 0))
        self._add_divider(main_left, row); row += 1

        # ---- buttons
        btns = ctk.CTkFrame(main_left, fg_color="transparent")
        btns.grid(row=row, column=0, sticky="w", padx=65, pady=(6, 8)); row += 1
        self.download_btn = ctk.CTkButton(btns, text="Download", width=140, fg_color=theme.ACCENT,
                                          hover_color=theme.ACCENT_HOVER, command=self._on_download)
        self.download_btn.grid(row=0, column=0, padx=(7, 12))
        self.cancel_btn = ctk.CTkButton(btns, text="Cancel", width=140, state="disabled",
                                        fg_color=theme.CANCEL, hover_color=theme.CANCEL_HOVER,
                                        command=self._on_cancel)
        self.cancel_btn.grid(row=0, column=1, padx=(0, 12))
        ctk.CTkButton(btns, text="Open Folder", width=140, fg_color=theme.GREY,
                      hover_color=theme.GREY_HOVER, command=self._open_output_folder
                      ).grid(row=0, column=2)

        # ---- progress + status
        self.progress = ctk.CTkProgressBar(main_left, progress_color=theme.PROGRESS, fg_color=theme.INSET)
        self.progress.grid(row=row, column=0, sticky="ew", padx=12, pady=(6, 4)); row += 1
        self.progress.set(0)

        status_row = ctk.CTkFrame(main_left, fg_color="transparent")
        status_row.grid(row=row, column=0, sticky="w", padx=12, pady=(0, 12))
        self.status_label = ctk.CTkLabel(status_row, text="Idle", anchor="w")
        self.status_label.grid(row=0, column=0, sticky="w")
        self.dl_spinner = Spinner(status_row)
        self.dl_spinner.grid(row=0, column=1, padx=(6, 0))

    def _build_right(self, main_right):
        main_right.grid_rowconfigure(4, weight=1)       # the log takes what's left

        # thumbnail (big, top)
        self.thumb_label = ctk.CTkLabel(main_right, text="No thumbnail", width=THUMB_SIZE[0],
                                        height=THUMB_SIZE[1], fg_color=theme.INSET, corner_radius=8)
        self.thumb_label.grid(row=0, column=0, padx=16, pady=(16, 10))

        # title + duration + uploader under it
        self.title_label = ctk.CTkLabel(main_right, text="No title", anchor="w", justify="left",
                                        font=ctk.CTkFont(size=14, weight="bold"),
                                        wraplength=THUMB_SIZE[0])
        self.title_label.grid(row=1, column=0, sticky="ew", padx=16)
        info_row = ctk.CTkFrame(main_right, fg_color="transparent")
        info_row.grid(row=2, column=0, sticky="w", padx=16, pady=(2, 8))
        self.duration_label = ctk.CTkLabel(info_row, text="No duration", anchor="w", text_color="gray")
        self.duration_label.grid(row=0, column=0, sticky="w", padx=(0, 18))
        self.uploader_label = ctk.CTkLabel(info_row, text="No uploader", anchor="w", text_color="gray")
        self.uploader_label.grid(row=0, column=1, sticky="w")

        # Activity log
        log_head = ctk.CTkFrame(main_right, fg_color="transparent")
        log_head.grid(row=3, column=0, sticky="ew", pady=(0, 5))
        log_head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(log_head, text="Activity log:", font=ctk.CTkFont(size=18, weight="bold"),
                     text_color="white").grid(row=0, column=0, sticky="w", padx=10)
        ctk.CTkButton(log_head, width=28, height=28, text="Clear", fg_color=theme.ACCENT,
                      hover_color=theme.ACCENT_HOVER, command=self._clear_log
                      ).grid(row=0, column=1, sticky="e", padx=(0, 26), pady=(5, 0))

        log_frame = ctk.CTkFrame(main_right, fg_color="transparent")
        log_frame.grid(row=4, column=0, sticky="nsew")
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_rowconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, wrap="word", bg=theme.LOG_BG, fg=theme.LOG_FG,
                                font=LOG_FONT, borderwidth=0, highlightthickness=0, width=10, height=4)
        self.log_text.grid(row=0, column=0, sticky="nsew", padx=10, pady=(0, 10))
        scroll = ctk.CTkScrollbar(log_frame, orientation="vertical", command=self.log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns", pady=(0, 10))
        self.log_text.configure(yscrollcommand=scroll.set, state="disabled")
        self._append_log("Ready. Paste a YouTube link to begin.")

    # ============================================================ settings
    def _apply_settings(self):
        self.out_dir_var.set(self.cfg.get("out_dir"))
        self.playlist_var.set(bool(self.cfg.get("allow_playlist")))
        self.fname_entry.delete(0, "end")
        self.fname_entry.insert(0, self.cfg.get("template"))

        fmt, quality = str(self.cfg.get("audio_format")).lower(), str(self.cfg.get("audio_quality"))
        for label, f, q in AUDIO_CHOICES:
            if f == fmt and q == quality:
                self._audio_selected = label
        self.format_var.set(self.cfg.get("mode"))
        self._shown_mode = "Video"           # menu currently holds the video list
        self._on_mode_change()

    def _save_settings(self):
        if self.format_var.get() == "Audio":
            self._audio_selected = self.res_var.get()
        fmt, quality = AUDIO_BY_LABEL.get(self._audio_selected, ("mp3", "192"))
        self.cfg.update(
            out_dir=self.out_dir_var.get().strip(),
            mode=self.format_var.get(),
            allow_playlist=bool(self.playlist_var.get()),
            audio_format=fmt.upper(),
            audio_quality=quality,
            template=self.fname_entry.get().strip(),
        )
        self.cfg.save()

    # ============================================================ window
    def _center_window(self):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 4
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _set_icon(self, announce: bool = False):
        """Your logo (or a blank icon) instead of CustomTkinter's default."""
        path, note = window_icon_path(USE_LOGO)
        if announce and note:
            self._append_log(note)
        try:
            self.iconbitmap(path)
        except Exception as exc:            # e.g. Linux can't use .ico files
            log.info("Could not set window icon: %s", exc)

    def _apply_title_bar(self):
        """Dark title bar on Windows 10/11, applied to OUR window (the old code
        grabbed whichever window was in front when the script started)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            dwm = ctypes.windll.dwmapi

            def set_attr(attr, value):
                c_val = ctypes.c_int(value)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(c_val), ctypes.sizeof(c_val))

            set_attr(20, 1)            # immersive dark mode (Win10 2004+/Win11)
            set_attr(19, 1)            # same flag on older Win10 builds
            set_attr(35, 0x00121212)   # caption color (Win11)
            set_attr(36, 0x00FFFFFF)   # caption text color (Win11)
        except Exception:
            pass

    def _warn_if_no_ffmpeg(self):
        if self.downloader.ffmpeg:
            self._append_log(f"FFmpeg found: {self.downloader.ffmpeg}")
            return
        self._append_log("FFmpeg not found. Video downloads as a single file and MP3 conversion is disabled.")
        messagebox.showwarning(
            "FFmpeg not found",
            "FFmpeg was not found.\n\n"
            "Without it the app can't merge the best video+audio or convert to MP3.\n"
            "Put ffmpeg.exe in a folder named 'ffmpeg' next to the app, or install FFmpeg.")

    def _on_close(self):
        if self._downloading:
            if not messagebox.askyesno("Quit", "A download is in progress. Quit anyway?"):
                return
            self._cancel.set()
        self._save_settings()
        self.activity_log.write("Session ended")
        self.destroy()

    # ============================================================ helpers
    def _append_log(self, text: str):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{time.strftime(LOG_TIME_FORMAT)}] {text}\n")
        self.activity_log.write(text)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _set_status(self, text: str):
        self.status_label.configure(text=text)

    def _set_progress(self, pct: float | None):
        """pct=None shows a moving bar (size unknown / processing)."""
        if pct is None:
            if not self._indeterminate:
                self.progress.configure(mode="indeterminate")
                self.progress.start()
                self._indeterminate = True
        else:
            if self._indeterminate:
                self.progress.stop()
                self.progress.configure(mode="determinate")
                self._indeterminate = False
            self.progress.set(max(0.0, min(1.0, pct)))

    def _on_mode_change(self):
        """Video: drop-down lists resolutions. Audio: lists MP3/M4A qualities."""
        new_mode = self.format_var.get()
        if self._shown_mode == "Video":
            self._video_selected = self.res_var.get()
        else:
            self._audio_selected = self.res_var.get()
        self._shown_mode = new_mode

        if new_mode == "Audio":
            self.res_lbl.configure(text="Quality:")
            self.res_menu.configure(values=[c[0] for c in AUDIO_CHOICES])
            self.res_var.set(self._audio_selected)
        else:
            self.res_lbl.configure(text="Resolution:")
            self.res_menu.configure(values=self._video_labels)
            self.res_var.set(self._video_selected if self._video_selected in self._video_labels
                             else self._video_labels[0])

    def _choose_folder(self):
        folder = filedialog.askdirectory(initialdir=self.out_dir_var.get() or os.path.expanduser("~"))
        if folder:
            self.out_dir_var.set(folder)
            self._save_settings()

    def _open_output_folder(self):
        """Open the Save-to folder; highlight the last finished file if there is one."""
        folder = self.out_dir_var.get().strip() or os.path.expanduser("~/Downloads")
        select = self._last_paths[-1] if self._last_paths else None
        if not os.path.isdir(folder):
            messagebox.showwarning("Folder", "That folder doesn't exist yet. It is created on the first download.")
            return
        if not open_folder(folder, select):
            messagebox.showwarning("Folder", "Could not open that folder.")

    # ============================================================== fetch
    def _paste_and_fetch(self):
        try:
            clip = self.clipboard_get().strip()
        except tk.TclError:
            clip = ""
        if not clip:
            self._append_log("Clipboard empty or no text available.")
            return
        self.url_var.set(clip)
        self._append_log("Pasted URL from clipboard.")
        self._fetch_from_entry(force=True)

    def _fetch_from_entry(self, force: bool = False):
        url = self.url_var.get().strip()
        if not url or self._downloading:
            return
        if not looks_like_url(url):
            self._set_status("That doesn't look like a link")
            return
        if not force and url == self._last_fetch_url:
            return
        self._last_fetch_url = url
        self._fetch_token += 1
        token = self._fetch_token
        self._last_info = None
        self._height_by_label = {AUTO_LABEL: None}
        self._video_labels = ["Fetching..."]
        self._video_selected = "Fetching..."
        if self.format_var.get() == "Video":
            self.res_menu.configure(values=["Fetching..."])
            self.res_var.set("Fetching...")
        self.fetch_spinner.start()
        self._set_status("Fetching video info...")
        self._append_log("Fetching formats and size estimates...")
        threading.Thread(target=self._fetch_worker,
                         args=(token, url, bool(self.playlist_var.get())), daemon=True).start()

    def _fetch_worker(self, token: int, url: str, allow_playlist: bool):
        waited_notice = False
        while True:
            try:
                info = self.downloader.fetch_info(url, allow_playlist)
                break
            except Exception as exc:
                if token != self._fetch_token:
                    return                       # a newer link replaced this one
                err = classify(exc, is_online())
                if err.kind == ErrorKind.NETWORK:
                    if not waited_notice:
                        waited_notice = True
                        self.events.put(("status", "No internet. Will fetch when it's back..."))
                        self.events.put(("log", "No internet. Waiting, then fetching automatically."))
                    while token == self._fetch_token and not is_online():
                        time.sleep(3)
                    if token != self._fetch_token:
                        return
                    continue
                log.warning("Fetch failed: %s", err.detail)
                self.events.put(("fetch_error", (token, err)))
                return
        if token != self._fetch_token:
            return
        self.events.put(("info", (token, info)))
        self.events.put(("thumb", (token, _load_thumbnail(info.thumbnail))))

    # ============================================================ download
    def _on_download(self):
        if self._downloading:
            return
        url = self.url_var.get().strip()
        if not looks_like_url(url):
            messagebox.showwarning("No URL", "Please paste a valid YouTube URL first.")
            return
        if self._last_info and self._last_info.is_playlist and not self.playlist_var.get():
            messagebox.showinfo("Playlist", "This link is a playlist.\n\n"
                                "Tick the \"Playlist\" box to download all of it.")
            return

        outdir = os.path.abspath(self.out_dir_var.get().strip() or os.path.expanduser("~/Downloads"))
        try:
            os.makedirs(outdir, exist_ok=True)
            free = shutil.disk_usage(outdir).free
        except OSError as exc:
            messagebox.showerror("Folder problem", f"Can't use that folder:\n{exc}")
            return
        if free < 300 * 1024 * 1024 and not messagebox.askyesno(
                "Low disk space", f"Only {human_size(free)} free there. Continue anyway?"):
            return

        audio_only = self.format_var.get() == "Audio"
        selected = self.res_var.get()
        fmt, quality = AUDIO_BY_LABEL.get(selected, ("mp3", "192"))
        opts = DownloadOptions(
            url=url,
            outdir=outdir,
            template=normalize_template(self.fname_entry.get()),
            audio_only=audio_only,
            height=None if audio_only else self._height_by_label.get(selected),
            audio_format=fmt,
            audio_quality=quality,
            allow_playlist=bool(self.playlist_var.get()),
        )
        self._save_settings()

        self._cancel = threading.Event()
        self._downloading = True
        self._last_paths = []
        self.download_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self._set_progress(0.0)
        self.dl_spinner.start()
        self._set_status("Starting download...")
        self._append_log(f"Starting download: {'audio ' + selected if audio_only else selected}")
        self.activity_log.write(f"  URL: {url}  |  Save to: {outdir}")
        threading.Thread(target=self._download_worker, args=(opts, self._cancel), daemon=True).start()

    def _download_worker(self, opts: DownloadOptions, cancel: threading.Event):
        cb = Callbacks(
            log=lambda m: self.events.put(("log", m)),
            status=lambda m: self.events.put(("status", m)),
            progress=lambda d: self.events.put(("progress", d)),
        )
        try:
            paths, errors = self.downloader.download(opts, cb, cancel)
            self.events.put(("done", {"paths": paths, "errors": errors}))
        except DownloadCancelled:
            self.events.put(("cancelled", None))
        except DownloadFailed as exc:
            self.events.put(("failed", exc.error))
        except Exception as exc:
            log.exception("Unexpected download error")
            self.events.put(("failed", classify(exc, is_online())))

    def _on_cancel(self):
        if self._downloading:
            self._cancel.set()
            self.cancel_btn.configure(state="disabled")
            self._set_status("Cancelling...")
            self._append_log("Cancel requested...")
        else:
            self._append_log("No active download to cancel.")

    def _finish_download(self):
        self._downloading = False
        self.dl_spinner.stop()
        self.download_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")

    # ============================================================== events
    def _poll_events(self):
        try:
            for _ in range(300):
                kind, payload = self.events.get_nowait()
                handler = getattr(self, f"_ev_{kind}", None)
                if handler:
                    try:
                        handler(payload)
                    except Exception:
                        log.exception("Error handling event %s", kind)
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _ev_log(self, text):
        self._append_log(text)

    def _ev_status(self, text):
        self._set_status(text)

    def _ev_progress(self, p: dict):
        if "text" in p:
            self._set_progress(None)
            self._set_status(p["text"])
            return
        parts = []
        if p.get("count") and p["count"] > 1 and p.get("index"):
            parts.append(f"Video {p['index']} of {p['count']}")
        pct = p.get("pct")
        stage = p.get("stage", "Downloading")
        parts.append(f"{stage} {pct * 100:.1f}%" if pct is not None
                     else f"{stage} {human_size(p.get('downloaded', 0))}")
        if p.get("speed"):
            parts.append(f"Speed: {human_size(p['speed'])}/s")
        if p.get("eta"):
            eta = format_seconds(p["eta"])
            if eta:
                parts.append(f"Time: {eta}")
        self._set_progress(pct)
        self._set_status(" — ".join(parts))

    def _ev_info(self, payload):
        token, info = payload
        if token != self._fetch_token:
            return
        self._last_info = info
        self.activity_log.write(f"  Video: {info.title}  |  By: {info.uploader}")
        self.title_label.configure(text=info.title)
        if info.is_playlist:
            self.duration_label.configure(text=f"Playlist: {info.count} videos")
        else:
            dur = format_seconds(info.duration) if info.duration else None
            self.duration_label.configure(text=f"Duration: {dur or 'Unknown'}")
        self.uploader_label.configure(text=f"By: {info.uploader}")

        self._height_by_label = {label: height for label, height in info.options}
        self._video_labels = [label for label, _h in info.options]
        self._video_selected = self._video_labels[0]
        if self.format_var.get() == "Video":
            self.res_menu.configure(values=self._video_labels)
            self.res_var.set(self._video_labels[0])
        self.fetch_spinner.stop()
        if info.is_playlist and not self.playlist_var.get():
            self._set_status("Playlist found. Tick \"Playlist\" to download it all")
            self._append_log(f"This link is a playlist of {info.count} videos.")
        else:
            self._set_status("Ready")
            self._append_log("Resolutions updated.")

    def _ev_thumb(self, payload):
        token, img = payload
        if token != self._fetch_token:
            return
        if img is None:
            self.thumb_label.configure(image=None, text="Thumbnail failed to load")
            return
        photo = ctk.CTkImage(light_image=img, dark_image=img, size=THUMB_SIZE)
        self.thumb_label.configure(image=photo, text="")
        self.thumb_label._photo = photo      # keep a reference so it isn't garbage-collected

    def _ev_fetch_error(self, payload):
        token, err = payload
        if token != self._fetch_token:
            return
        self.fetch_spinner.stop()
        self._video_labels = [AUTO_LABEL]
        self._video_selected = AUTO_LABEL
        if self.format_var.get() == "Video":
            self.res_menu.configure(values=[AUTO_LABEL])
            self.res_var.set(AUTO_LABEL)
        self._set_status(err.title)
        self._append_log(f"{err.title}: {err.message}")
        if err.detail and err.kind == ErrorKind.UNKNOWN:
            self._append_log(f"Details: {err.detail[:300]}")

    def _ev_done(self, payload):
        self._finish_download()
        self._set_progress(1.0)
        self._last_paths = payload["paths"]
        for path in payload["paths"]:
            self._append_log(f"Saved: {path}")
        errors = payload["errors"]
        if errors:
            self._set_status(f"Finished with {len(errors)} error(s). See the log")
        else:
            self._set_status("✅ Download Completed!")
        if winsound:
            try:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                pass

    def _ev_failed(self, err: FriendlyError):
        self._finish_download()
        self._set_progress(0.0)
        self._set_status("Failed")
        self._append_log(f"{err.title}: {err.message}")
        if err.detail and err.kind == ErrorKind.UNKNOWN:
            self._append_log(f"Details: {err.detail}")
        messagebox.showerror(err.title, err.message)

    def _ev_cancelled(self, _payload):
        self._finish_download()
        self._set_progress(0.0)
        self._set_status("Cancelled")
        self._append_log("Download cancelled by user.")
