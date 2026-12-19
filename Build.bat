@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (set "PYTHON_CMD=python") else (set "PYTHON_CMD=py -3")
%PYTHON_CMD% -m venv .venv || goto fail
.venv\Scripts\python.exe -m pip install pyinstaller || goto fail
.venv\Scripts\python.exe -m PyInstaller --onefile --windowed --name VKPost --distpath . desktop.py || goto fail
echo VKPost.exe is ready.
pause
exit /b
:fail
echo Build failed. Check Python installation and Internet connection.
pause
exit /b 1
