#!/usr/bin/env bash
# Run every check and keep the raw output in docs/verification/ with a header
# (command, UTC time, directory, versions, working-tree status) and the exit code.
set -u
cd "$(dirname "$0")/.."
OUT=docs/verification
mkdir -p "$OUT"
PY="${PYTHON:-python3}"
TREE="$(git rev-parse --short HEAD 2>/dev/null || echo 'no commit (working tree only)')"
SUMMARY="$OUT/SUMMARY.md"
{
  echo "# Verification run"
  echo
  echo "- Started (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "- Directory: $(pwd)"
  echo "- Platform: $(uname -srm)"
  echo "- Python: $($PY --version 2>&1) | Node: $(node --version 2>/dev/null || echo none) | npm: $(npm --version 2>/dev/null || echo none)"
  echo "- Browser: $(google-chrome --version 2>/dev/null || echo 'not found')"
  echo "- Working tree: $TREE"
  echo "- Credentials in environment: none (PRISM_LLM_PROVIDER unset/none)"
  echo
  echo "| Check | Command | Exit code | Result line | Log |"
  echo "|---|---|---|---|---|"
} > "$SUMMARY"

run() { # name, command...
  local name="$1"; shift
  local log="$OUT/$name.log"
  {
    echo "# command: $*"
    echo "# started_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "# cwd: $(pwd)"
    echo "# working_tree: $TREE"
    echo
  } > "$log"
  "$@" >> "$log" 2>&1
  local code=$?
  echo >> "$log"; echo "# exit_code: $code" >> "$log"
  local last
  last="$(grep -v '^#' "$log" | grep -v '^\s*$' | grep -v 'agent-proxy\|accounts.google\|Allowed domains\|README.md for per-tool\|If a host that you know' | tail -1 | cut -c1-140 | sed 's/|/\\|/g')"
  echo "| $name | \`$*\` | $code | $last | \`$log\` |" >> "$SUMMARY"
  echo "$name: exit $code"
}

export PYTHONPATH="backend${PYTHONPATH:+:$PYTHONPATH}"
run lint            $PY -m ruff check backend tests scripts
run types           $PY -m mypy
run demo_check      $PY -m prism demo-check
run api_tests       $PY -m pytest tests --ignore=tests/browser -q -p no:cacheprovider
run failure_paths_repeat $PY -m pytest tests/test_changed_evidence.py tests/test_permissions.py tests/test_runs.py -q -p no:cacheprovider
run web_install     npm --prefix frontend ci --no-audit --no-fund
run web_build       npm --prefix frontend run build
run web_unit        npm --prefix frontend test
run browser_tests   $PY -m pytest tests/browser -q -p no:cacheprovider
run benchmark       $PY scripts/benchmark.py
run export_docs     $PY scripts/export_docs.py
run matrix          $PY scripts/matrix.py
echo >> "$SUMMARY"; echo "- Finished (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$SUMMARY"
