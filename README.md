# YT DLoader
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-lightgrey)

A simple, dark-themed desktop app for downloading YouTube video and audio, built with Python,
[yt-dlp](https://github.com/yt-dlp/yt-dlp) and [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter).

![YT DLoader screenshot](docs/screenshot.png)

## Features

- **Video or audio:** best quality or a chosen resolution (merged to MP4), or MP3 (128/192/320 kbps) / M4A
- **Preview before downloading:** thumbnail, title, uploader, duration and estimated size per resolution
- **Playlists:** opt-in with one checkbox, with "Video X of Y" progress
- **Reliable:** safe Cancel, automatic resume after an internet drop, clear error messages (private video, age-restricted, region-blocked, rate-limited, ...)
- **Customizable:** filename template, save folder (remembered between runs)
- **Activity log:** shown in the app and saved with dates to `YTDLoader_log.txt`

## Download (Windows)

1. Get `YTDLoader.exe` from the [Releases page](https://github.com/vikhyatvarun/yt-dloader/releases).
2. Install FFmpeg once (needed to merge video + audio and to make MP3s): open PowerShell and run
   `winget install ffmpeg`. Or put `ffmpeg.exe` in a folder named `ffmpeg` next to `YTDLoader.exe`.
3. Double-click `YTDLoader.exe`.

> The exe is not code-signed, so Windows SmartScreen may show an "unknown publisher" warning, and some
> antivirus tools flag PyInstaller apps by mistake. If you prefer, run it from source (below).

## Run from source

Requires Python 3.10 or newer.

```powershell
git clone https://github.com/vikhyatvarun/yt-dloader.git
cd yt-dloader
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Build your own exe

First install the `pyinstaller` after installing all [requirements](https://github.com/vikhyatvarun/yt-dloader/blob/main/requirements.txt).

```
pip install pyinstaller
```
and then 

```

```

Or double-click `build_exe.bat` which does the same.

The result is `dist\YTDLoader.exe`.

## Configuration

Common settings are grouped in the `EASY TO ADJUST` block at the top of `ui/app.py`
(panel widths, thumbnail size, log font, logo on/off, log file on/off).

- **Log file:** `YTDLoader_log.txt` next to the exe (falls back to `%APPDATA%\YTDLoader` if that folder
  isn't writable). It rotates at about 2 MB.
- **Settings and error log:** `%APPDATA%\YTDLoader\config.json` and `app.log`.

## Project structure

```
main.py              entry point
core/                download logic, no UI code (easy to test)
  downloader.py      yt-dlp work, cancel, auto-resume
  errors.py          friendly error messages
  utils.py           internet check, sizes, paths
  config.py          saved settings
  activity_log.py    activity log file
  ffmpeg.py          finds FFmpeg
  logging_setup.py   technical log file
ui/                  the window (CustomTkinter)
assets/              logo.ico
tests/               unit tests
```

## Troubleshooting

- **Downloads suddenly fail, or "yt-dlp needs an update":** YouTube changes often. Run `pip install -U yt-dlp`
  (or rebuild the exe after updating).
- **"YouTube wants verification":** update yt-dlp, then try again later.
- **No MP3, or video and audio not merged:** FFmpeg is missing, see "Download" above.
- **Something else:** check `YTDLoader_log.txt` and open an issue with the last lines.

## Disclaimer

Use this tool only for content you own, that is in the public domain or under a Creative Commons licence,
or where you have permission to download it. Respect YouTube's Terms of Service and copyright law.
The author is not responsible for how it is used.

## Credits and licence

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter)
and [Pillow](https://python-pillow.org/). FFmpeg is a separate project with its own licence and is not
included in this repository.

Released under the [MIT License](LICENSE).
