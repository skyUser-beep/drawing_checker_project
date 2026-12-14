@echo off
REM Desktop app. Run setup_windows.bat once first.
call venv\Scripts\activate
python -m drawing_checker gui
