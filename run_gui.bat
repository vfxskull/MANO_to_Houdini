@echo off
REM Launch the Hand Tracking Pipeline GUI. Uses the system Python (needs tkinter,
REM which ships with python.org installers). The GUI itself calls the project venv
REM for the heavy work, so it opens even before the environment is set up.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py src\hand_pipeline_gui.py
) else (
    python src\hand_pipeline_gui.py
)
pause
