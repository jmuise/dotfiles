# scoop-update-weekly.ps1 - runs at every logon (via a Startup-folder launcher
# that install.ps1 writes) and upgrades all Scoop packages at most once every
# 7 days. A Scheduled Task would be the obvious tool, but Register-ScheduledTask
# is denied by endpoint-security policy on this machine (see the "Logon sync"
# section of install.ps1), so this throttles itself instead.
#
# The launcher runs it under Windows PowerShell (powershell.exe), not Scoop's
# pwsh, so that Scoop can upgrade pwsh itself. An app that is open at the time
# (Windows Terminal, say) fails to upgrade and is picked up on the next run.
#
# Output goes to %LOCALAPPDATA%\dotfiles\scoop-update.log (last run only).
# Run it by hand with -Force to upgrade now regardless of the 7-day throttle.

param([switch]$Force)

$stateDir = Join-Path $env:LOCALAPPDATA "dotfiles"
$stampFile = Join-Path $stateDir "scoop-update.last"
$logFile = Join-Path $stateDir "scoop-update.log"
$intervalDays = 7

if (-not (Get-Command scoop -ErrorAction SilentlyContinue)) { exit 0 }
New-Item -ItemType Directory -Force $stateDir | Out-Null

if (-not $Force -and (Test-Path $stampFile)) {
  $age = (Get-Date) - (Get-Item $stampFile).LastWriteTime
  if ($age.TotalDays -lt $intervalDays) { exit 0 }
}

# Stamp before running, so a run that hangs or is killed at logoff is not
# retried at every logon in between.
Set-Content -Path $stampFile -Value (Get-Date -Format o) -Encoding ASCII

# Scoop prints with Write-Host, so capture every stream (*>&1), not just 1 and 2.
& {
  "scoop update started $(Get-Date -Format o)"
  scoop update
  scoop update *
  "scoop update finished $(Get-Date -Format o)"
} *>&1 | Out-File -FilePath $logFile -Encoding UTF8
