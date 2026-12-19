@echo off
cd /d "%~dp0"
if exist VKPost.exe (
  start "" "VKPost.exe"
  exit /b
)
where py >nul 2>nul
if errorlevel 1 (set "PYTHON_CMD=python") else (set "PYTHON_CMD=py -3")
%PYTHON_CMD% desktop.py
if errorlevel 1 (
  echo Install Python 3.10+ with Tcl/Tk from https://www.python.org/downloads/windows/
  pause
)
