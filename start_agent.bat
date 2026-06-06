@echo off
echo Starting Paper Trading Agent...
cd /d "%~dp0"
call .venv\Scripts\activate
cd agent
python main.py --fast
pause
