@echo off
cd /d "%~dp0"
py -3.13 run.py
if errorlevel 1 (
    echo.
    echo Failed to launch with py -3.13, trying python...
    python run.py
    pause
)
