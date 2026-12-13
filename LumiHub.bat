@echo off
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
  echo LumiHub n'est pas encore installe : lance d'abord Installer.bat
  pause
  exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0lumihub\app.py"
