# Creates Desktop and Start Menu shortcuts for RSS Feed Studio
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = Join-Path $root 'Launch-RSSFeedStudio.vbs'
$icon = Join-Path $root 'app\assets\icon.ico'

$wsh = New-Object -ComObject WScript.Shell
$dirs = @(
    [Environment]::GetFolderPath('Desktop'),
    [Environment]::GetFolderPath('Programs')
) | Where-Object { $_ -and (Test-Path $_) }

foreach ($dir in $dirs) {
    $lnkPath = Join-Path $dir 'RSS Feed Studio.lnk'
    $sc = $wsh.CreateShortcut($lnkPath)
    $sc.TargetPath = 'wscript.exe'
    $sc.Arguments = "`"$target`""
    $sc.WorkingDirectory = $root
    if (Test-Path $icon) { $sc.IconLocation = $icon }
    $sc.Description = 'RSS Feed Studio — Automate Inoreader RSS feeds for websites and Reddit'
    $sc.Save()
    Write-Output "Created shortcut: $lnkPath"
}
