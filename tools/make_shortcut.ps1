param([string]$Root)
$Root = (Resolve-Path $Root).Path
$py  = Join-Path $Root '.venv\Scripts\pythonw.exe'
$app = Join-Path $Root 'lumihub\app.py'
$ico = Join-Path $Root 'lumihub\web\icon.ico'
$shell = New-Object -ComObject WScript.Shell
$dirs = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
foreach ($dir in $dirs) {
  if (-not $dir) { continue }
  $lnk = $shell.CreateShortcut((Join-Path $dir 'LumiHub.lnk'))
  $lnk.TargetPath = $py
  $lnk.Arguments = '"' + $app + '"'
  $lnk.WorkingDirectory = $Root
  $lnk.IconLocation = $ico
  $lnk.Description = 'Toutes tes lampes au meme endroit'
  $lnk.Save()
  Write-Host ("  Raccourci cree : " + (Join-Path $dir 'LumiHub.lnk'))
}
