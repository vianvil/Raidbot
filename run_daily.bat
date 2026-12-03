@echo off
rem Used by the Windows scheduled task. Output goes to logs\scheduled.log.
cd /d "%~dp0"
set PYTHONUTF8=1
set "PY=python"
if exist "state\python_path.txt" set /p PY=<"state\python_path.txt"
if not exist logs mkdir logs
"%PY%" main.py run --unattended >> logs\scheduled.log 2>&1
