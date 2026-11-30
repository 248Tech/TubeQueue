# Saves your Telegram bot token (from @BotFather) into helper\config.json and restarts the helper.
# The token is typed here (hidden) so it never appears in chat logs or command history.
#   .\telegram-setup.ps1              set the token
#   .\telegram-setup.ps1 -Allow 1234  allow a Telegram user id to control the TV
param([long]$Allow)
$ErrorActionPreference = 'Stop'
$cfgPath = Join-Path $PSScriptRoot 'helper\config.json'
# Works on Windows PowerShell 5.1 (no -AsHashtable there).
$cfg = @{}
if (Test-Path $cfgPath) { (Get-Content $cfgPath -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $cfg[$_.Name] = $_.Value } }

if ($Allow) {
    $ids = [System.Collections.ArrayList]@($cfg['telegram_allowed_ids'] | Where-Object { $_ })
    if ($ids -notcontains $Allow) { [void]$ids.Add($Allow) }
    $cfg['telegram_allowed_ids'] = @($ids)
    $cfg | ConvertTo-Json -Depth 5 | Set-Content $cfgPath -Encoding utf8
    Write-Host "Allowed ids: $($ids -join ', ')"
} else {
    $sec = Read-Host 'Paste the bot token from @BotFather' -AsSecureString
    $token = [Net.NetworkCredential]::new('', $sec).Password.Trim()
    if ($token -notmatch '^\d+:[A-Za-z0-9_-]{30,}$') { throw 'That does not look like a bot token (expected 123456:ABC...).' }
    try { $me = Invoke-RestMethod "https://api.telegram.org/bot$token/getMe" -TimeoutSec 15 }
    catch { throw "Telegram rejected the token: $($_.Exception.Message)" }
    Write-Host "Token OK - bot is @$($me.result.username)" -ForegroundColor Green
    $cfg['telegram_token'] = $token
    if (-not $cfg.ContainsKey('telegram_allowed_ids')) { $cfg['telegram_allowed_ids'] = @() }
    $cfg | ConvertTo-Json -Depth 5 | Set-Content $cfgPath -Encoding utf8
    Write-Host "Saved to $cfgPath"
    Write-Host "Message @$($me.result.username) in Telegram; it replies with your user id. Then run: .\telegram-setup.ps1 -Allow <id>" -ForegroundColor Cyan
}

# Restart the helper (keeps the current bind setting).
$lan = $cfg['bind'] -eq '0.0.0.0'
& (Join-Path $PSScriptRoot 'install.ps1') -Lan:$lan | Out-Null
Write-Host 'Helper restarted.'
