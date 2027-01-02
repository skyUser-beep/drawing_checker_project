@echo off
set PYTHONPATH=%~dp0backend
REM Usage: check_folder.bat C:\path\to\drawings plate
REM Checks every .dxf/.dwg/.pdf in the folder; reports go to .\reports
call venv\Scripts\activate
python -m drawing_checker batch %1 --category %2 --out-dir reports --db data\history.db
start reports
