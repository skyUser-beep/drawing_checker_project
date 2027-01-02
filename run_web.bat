@echo off
set PYTHONPATH=%~dp0backend
REM Web app at http://127.0.0.1:8000
call venv\Scripts\activate
start http://127.0.0.1:8000
python -m drawing_checker web
