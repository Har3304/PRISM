# One-command demo on Windows: sets up on first run, then serves http://127.0.0.1:8000
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path .venv) -or -not (Test-Path frontend\dist\index.html)) { & (Join-Path $PSScriptRoot "setup.ps1") }
Write-Host "PRISM is starting at http://127.0.0.1:8000 - press 'Open the demo'. Ctrl+C to stop."
& .\.venv\Scripts\python.exe -m prism serve
