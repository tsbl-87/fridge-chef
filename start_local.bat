@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 未找到 .venv。请先按 README 的「离线安装」准备本地依赖，再双击本文件。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" run_local.py %*
if errorlevel 1 pause
