
@echo off
set PYTHONPATH=%~dp0backend
REM One-time setup. Use Python 3.11 or 3.12 for best package compatibility.

python -m venv venv
call venv\Scripts\activate

python -m pip install --upgrade pip
pip install -r backend\requirements.txt

python -m drawing_checker make-sample

echo.
echo Setup done.
echo Try: run_gui.bat or run_web.bat
pause

