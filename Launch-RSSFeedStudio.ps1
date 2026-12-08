# Launches RSS Feed Studio in a standalone Windows app window (no console window)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pyw) { $pyw = (Get-Command python.exe).Source }
Start-Process -FilePath $pyw -ArgumentList "`"$root\app\server.py`"" -WorkingDirectory $root -WindowStyle Hidden
