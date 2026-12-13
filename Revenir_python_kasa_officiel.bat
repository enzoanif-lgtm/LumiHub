@echo off
title LumiHub - retour a python-kasa officiel
echo Remplacement de la version TPAP par python-kasa officiel...
"%~dp0.venv\Scripts\python.exe" -m pip install --force-reinstall --no-deps "python-kasa==0.13.0" --disable-pip-version-check
echo.
echo Termine. Attention : relancer Installer.bat remettra la version TPAP.
pause
