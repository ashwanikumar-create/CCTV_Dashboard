
@echo off
title CCTV Dashboard

echo =================================
echo      CCTV DASHBOARD STARTING
echo =================================

echo Starting Frontend...
start "CCTV Frontend" cmd /k "cd /d %~dp0frontend && python -m http.server 3002"

echo Starting Backend...
start "CCTV Backend" cmd /k "cd /d %~dp0backend && call venv\Scripts\activate.bat && uvicorn main:app --reload --port 8000"

echo.
echo =================================
echo      SERVERS STARTED
echo =================================
echo Frontend: http://192.168.11.210:3002
echo Backend:  http://192.168.11.210:8000
echo =================================

pause
