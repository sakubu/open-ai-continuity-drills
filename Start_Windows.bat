@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
    py -3 src\gui_runner.py
) else (
    python src\gui_runner.py
)
if errorlevel 1 (
    echo Could not start the application. Check Python 3.10+ and Tkinter installation.
    pause
)
