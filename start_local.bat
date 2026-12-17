@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [FridgeChef] .venv not found. See README for offline setup.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" run_local.py %*
if errorlevel 1 pause
