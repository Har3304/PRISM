#!/usr/bin/env bash
# One-time setup on Linux/macOS: Python environment, dependencies, web build, database.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
"$PY" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ is required"'
[ -d .venv ] || "$PY" -m venv .venv
. .venv/bin/activate
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.lock
python -m pip install -q -e . --no-deps
if command -v npm >/dev/null 2>&1; then
  (cd frontend && npm ci --no-audit --no-fund && npm run build)
else
  echo "npm not found: the API will run, but the web app needs Node.js 18+ to build (https://nodejs.org)." >&2
fi
python -m prism migrate
echo "Setup complete. Start with: scripts/demo.sh"
