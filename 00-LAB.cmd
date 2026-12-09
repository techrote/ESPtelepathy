@echo off
setlocal
cd /d "%~dp0"
py -3.12 --version >nul 2>&1
if errorlevel 1 (
  echo Install Python 3.12 with the Windows Python launcher, then run this file again.
  echo The synthetic laboratory needs no extra Python packages.
  pause
  exit /b 1
)
echo Open http://127.0.0.1:8781 after the server starts. Ctrl+C stops it.
py -3.12 -m host.esptelepathy_host lab %*
if errorlevel 1 pause
