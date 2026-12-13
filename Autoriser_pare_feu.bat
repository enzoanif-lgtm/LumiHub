@echo off
rem Autorise les reponses des lampes TP-Link (UDP) a traverser le pare-feu Windows.
fltmc >nul 2>&1 || (
  echo Demande des droits administrateur...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
netsh advfirewall firewall delete rule name="LumiHub - lampes TP-Link" >nul 2>&1
netsh advfirewall firewall add rule name="LumiHub - lampes TP-Link" dir=in action=allow protocol=UDP remoteport=9999,20002,20004 remoteip=localsubnet profile=any enable=yes
if errorlevel 1 (
  echo Echec de l'ajout de la regle.
) else (
  echo Regle de pare-feu ajoutee. Relance LumiHub puis clique sur Rechercher.
)
pause
