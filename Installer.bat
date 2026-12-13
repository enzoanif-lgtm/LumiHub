@echo off
setlocal EnableExtensions
title Installation de LumiHub
cd /d "%~dp0"
echo.
echo   ================================
echo      Installation de LumiHub
echo   ================================
echo.

set "PY="
call :findpy
if not defined PY goto nopython

:install
echo [1/3] Python trouve :
%PY% --version
echo.
echo [2/3] Installation des modules (1 a 2 minutes)...
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto fail
rem python-kasa avec le support TPAP (version non officielle, voir vendor\LISEZMOI-python-kasa.txt)
".venv\Scripts\python.exe" -m pip install --force-reinstall --no-deps "vendor\python_kasa-0.13.0-py3-none-any.whl" --disable-pip-version-check -q
if errorlevel 1 goto fail
echo.
echo [3/3] Creation des raccourcis (Bureau + menu Demarrer)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\make_shortcut.ps1" -Root "%~dp0."
echo.
echo   Installation terminee ! Lance LumiHub avec le raccourci du Bureau.
echo.
choice /c ON /m "Lancer LumiHub maintenant"
if errorlevel 2 goto end
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0lumihub\app.py"
goto end

:findpy
for %%C in ("py -3.13" "py -3.12" "py -3.11" "py -3" "python") do (
  if not defined PY (
    %%~C -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul && set "PY=%%~C"
  )
)
if defined PY exit /b
for %%P in ("%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%ProgramFiles%\Python313\python.exe" "%ProgramFiles%\Python312\python.exe") do (
  if not defined PY if exist "%%~P" set "PY="%%~P""
)
exit /b

:nopython
echo Python 3.11 ou plus recent est introuvable.
echo Installation automatique de Python 3.12 avec winget...
echo.
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
call :findpy
if defined PY goto install
echo.
echo Impossible de trouver Python apres l'installation.
echo Installe-le depuis https://www.python.org/downloads/
echo en cochant "Add python.exe to PATH", puis relance Installer.bat.
goto end

:fail
echo.
echo Une erreur est survenue pendant l'installation. Verifie ta connexion
echo internet puis relance Installer.bat.

:end
echo.
pause
