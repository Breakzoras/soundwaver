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
venv\Scripts\python.exe app.py
pause
