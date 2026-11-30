# TubeQueue installer for Windows: starts the helper at login (Startup folder, no admin) and starts it now.
#   .\install.ps1              helper only reachable from this PC (Chrome runs here)
#   .\install.ps1 -Lan         reachable from other devices on your network
#   .\install.ps1 -Uninstall   stop the helper and remove the Startup shortcut
param([switch]$Lan, [switch]$Uninstall, [string]$Tv)
$ErrorActionPreference = 'Stop'

$helper = Join-Path $PSScriptRoot 'helper\tubequeue.py'
$cfgPath = Join-Path $PSScriptRoot 'helper\config.json'
$lnkPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'TubeQueue Helper.lnk'

function Stop-Helper {
    Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -like '*tubequeue.py*' |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
}

if ($Uninstall) {
    Stop-Helper
    Remove-Item $lnkPath -ErrorAction SilentlyContinue
    Write-Host 'TubeQueue helper stopped and removed from Startup (config kept).'
    return
}

$pythonw = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
if (-not $pythonw) {
    $pythonw = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\pythonw.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $pythonw) { throw 'pythonw.exe not found - install Python 3.10+ (winget install Python.Python.3.12).' }
if (-not (Get-Command adb -ErrorAction SilentlyContinue) -and
    -not (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Google.PlatformTools*" -ErrorAction SilentlyContinue)) {
    Write-Warning 'adb not found. Install it with: winget install Google.PlatformTools'
}

# Config
# Works on Windows PowerShell 5.1 (no -AsHashtable there).
$cfg = @{}
if (Test-Path $cfgPath) { (Get-Content $cfgPath -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $cfg[$_.Name] = $_.Value } }
$cfg['bind'] = if ($Lan) { '0.0.0.0' } else { '127.0.0.1' }
if ($Tv) { $cfg['tv_ip'] = $Tv }
$cfg | ConvertTo-Json -Depth 5 | Set-Content $cfgPath -Encoding utf8

# Autostart
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($lnkPath)
$lnk.TargetPath = $pythonw
$lnk.Arguments = "`"$helper`""
$lnk.WorkingDirectory = Split-Path $helper
$lnk.Description = 'TubeQueue helper (YouTube -> Fire TV)'
$lnk.Save()
Write-Host "Autostart shortcut: $lnkPath"

Stop-Helper
Start-Process $pythonw -ArgumentList "`"$helper`"" -WorkingDirectory (Split-Path $helper) -WindowStyle Hidden
Start-Sleep 2
$port = if ($cfg['port']) { $cfg['port'] } else { 8799 }
$up = [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
Write-Host ("Helper running: " + $up)
Write-Host "`nNext:"
Write-Host "  1. Fire TV: Settings > My Fire TV > Developer Options > ADB Debugging = ON"
Write-Host "  2. chrome://extensions > Developer mode > Load unpacked > $(Join-Path $PSScriptRoot 'extension')"
Write-Host "  3. Telegram bot (optional): .\telegram-setup.ps1"
