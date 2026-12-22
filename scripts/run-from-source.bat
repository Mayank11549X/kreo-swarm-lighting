@echo off
rem Runs the app from source. First run sets up a local Python environment.
cd /d "%~dp0.."
if not exist ".venv\Scripts\pythonw.exe" (
    echo Setting up for the first run...
    py -3 -m venv .venv || (echo Python 3.10 or newer is needed: https://www.python.org/downloads/ & pause & exit /b 1)
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -e . || (pause & exit /b 1)
)
start "" ".venv\Scripts\pythonw.exe" -m kreo_backlight %*
