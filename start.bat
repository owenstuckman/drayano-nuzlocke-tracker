@echo off
REM Launch the Drayano Nuzlocke Tracker (installs pywebview on first run)
cd /d "%~dp0"
python -c "import webview" 2>nul || python -m pip install -r requirements.txt
start "" pythonw app\main.py
