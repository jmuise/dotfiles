# profile.ps1 for Windows PowerShell 5.1 (the "Windows PowerShell" shortcut
# built into Windows). The real profile in this repo targets PowerShell 7+,
# so this just hands off to pwsh, keeping the terminal experience the same
# no matter which shortcut you happened to launch.
#
# Only hand off when 5.1 was opened as a plain interactive shell. Installers,
# scheduled tasks and tools run `powershell.exe -Command ...` / `-File ...`
# (often in a hidden console); handing those to an interactive pwsh would
# swallow their command and hang them waiting for input that never comes.
# Input piped into a plain `powershell` (e.g. `echo cmd | powershell`) is a
# script for 5.1 too, so don't hand that off either.
$launchArgs = [Environment]::GetCommandLineArgs() | Select-Object -Skip 1 |
  Where-Object { $_ -notmatch '^-(NoLogo|NoExit)$' }
if ($launchArgs -or [Console]::IsInputRedirected) { return }

if (Get-Command pwsh -ErrorAction SilentlyContinue) {
  pwsh
  exit $LASTEXITCODE
}

Write-Host "PowerShell 7 isn't installed — run: winget install --id Microsoft.PowerShell -e" -ForegroundColor Yellow
