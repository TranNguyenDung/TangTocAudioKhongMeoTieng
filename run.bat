@echo off
chcp 65001 >nul
cd /d "%~dp0"
python app.py
if errorlevel 1 (
  echo.
  echo Khong chay duoc app. Kiem tra Python va FFmpeg.
  pause
)
