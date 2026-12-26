@echo off
cd /d "%~dp0"
echo Starting HEASTY Restaurant App...
python --version
if errorlevel 1 (
  echo Python 3.10 or newer is required. Install Python and try again.
  pause
  exit /b 1
)
python server.py
pause
