@echo off
chcp 65001 >nul
title Soundwaver
cd /d "%~dp0"
echo.
echo   ============================================
echo       SOUNDWAVER - Audio Transcription
echo       http://localhost:4300
echo   ============================================
echo.

rem First run: build the app's own Python folder and install what it needs.
if not exist "venv\Scripts\python.exe" (
    where python >nul 2>nul
    if errorlevel 1 (
        echo   Python is not installed. Get it from https://www.python.org/downloads/
        echo   and tick "Add python.exe to PATH" during the install. Then run start.bat again.
        echo.
        pause
        exit /b 1
    )
    echo   First run: setting things up. This takes a minute or two, only once.
    echo.
    python -m venv venv
    if errorlevel 1 goto failed
    venv\Scripts\python.exe -m pip install --upgrade pip >nul
    venv\Scripts\pip.exe install -r requirements.txt
    if errorlevel 1 goto failed
    echo.
    echo   Done. Opening Soundwaver...
    echo.
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo   Note: FFmpeg was not found. Audio files work, but videos and big files need it.
    echo   Get it from https://ffmpeg.org/download.html or run:  winget install Gyan.FFmpeg
    echo.
)

venv\Scripts\python.exe app.py
pause
exit /b 0

:failed
echo.
echo   Setup did not finish. Check your internet connection and run start.bat again.
echo   If it keeps failing, delete the "venv" folder first.
echo.
pause
exit /b 1
