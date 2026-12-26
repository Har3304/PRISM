# One-time setup on Windows 11 (PowerShell): Python environment, dependencies, web build, database.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$py = if ($env:PYTHON) { $env:PYTHON } else { "python" }
& $py -c "import sys; assert sys.version_info >= (3, 11), 'Python 3.11+ is required'"
if (-not (Test-Path .venv)) { & $py -m venv .venv }
$venv = ".\.venv\Scripts\python.exe"
& $venv -m pip install -q --upgrade pip
& $venv -m pip install -q -r requirements.lock
& $venv -m pip install -q -e . --no-deps
if (Get-Command npm -ErrorAction SilentlyContinue) {
  Push-Location frontend
  npm ci --no-audit --no-fund
  npm run build
  Pop-Location
} else {
  Write-Warning "npm not found: the API will run, but the web app needs Node.js 18+ to build (https://nodejs.org)."
}
& $venv -m prism migrate
Write-Host "Setup complete. Start with: scripts\demo.ps1"
