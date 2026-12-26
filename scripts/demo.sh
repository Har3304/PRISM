#!/usr/bin/env bash
# One-command demo: sets up on first run, then serves http://127.0.0.1:8000 (no keys, no network needed after install).
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -d .venv ] || [ ! -f frontend/dist/index.html ]; then scripts/setup.sh; fi
. .venv/bin/activate
echo "PRISM is starting at http://127.0.0.1:${PRISM_PORT:-8000}  - press 'Open the demo'. Ctrl+C to stop."
exec python -m prism serve
