@echo off
cd /d "%~dp0"
call venv\Scripts\activate.bat
python -m pytest test -v --tb=short 2>&1
