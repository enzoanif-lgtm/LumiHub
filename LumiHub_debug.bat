@echo off
title LumiHub (debug)
echo Lancement de LumiHub avec les messages de diagnostic...
echo (journal aussi dans %APPDATA%\LumiHub\lumihub.log)
echo.
"%~dp0.venv\Scripts\python.exe" "%~dp0lumihub\app.py" --debug
pause
