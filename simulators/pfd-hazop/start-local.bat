@echo off
setlocal
cd /d "%~dp0"
echo Starting HAZOP backend on http://localhost:8010
python -m uvicorn api:app --host 127.0.0.1 --port 8010
