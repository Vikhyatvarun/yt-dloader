@echo off
cd /d "%~dp0"

if not exist .venv (
    python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -r requirements.txt pyinstaller

set ICON_ARGS=
if exist assets\logo.ico (
    set ICON_ARGS=--icon assets\logo.ico --add-data "assets;assets"
) else if exist logo.ico (
    set ICON_ARGS=--icon logo.ico --add-data "logo.ico;."
) else (
    echo NOTE: logo.ico not found, so the .exe will have no custom logo.
    echo       Put it in the assets folder, or run: python tools/make_icon.py my_logo.png
)

pyinstaller --noconfirm --clean --onefile --noconsole --name YTDLoader ^
    %ICON_ARGS% ^
    --collect-all customtkinter ^
    --collect-submodules yt_dlp ^
    main.py

echo.
echo Done. Your app is in the "dist" folder: dist\YTDLoader.exe
echo For video merging and MP3, put ffmpeg.exe in a folder named "ffmpeg"
echo next to YTDLoader.exe (dist\ffmpeg\ffmpeg.exe).
pause
