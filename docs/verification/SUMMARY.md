# Verification run

- Started (UTC): 2026-12-22T11:35:19Z
- Directory: /home/claude/PRISM
- Platform: Linux 6.18.44-fc-v4990 x86_64
- Python: Python 3.13.18 | Node: v22.23.5 | npm: 10.9.9
- Browser: Google Chrome for Testing 158.0.8127.107 
- Working tree: no commit (working tree only)
- Credentials in environment: none (PRISM_LLM_PROVIDER unset/none)

| Check | Command | Exit code | Result line | Log |
|---|---|---|---|---|
| lint | `python3 -m ruff check backend tests scripts` | 0 | All checks passed! | `docs/verification/lint.log` |
| types | `python3 -m mypy` | 0 | Success: no issues found in 28 source files | `docs/verification/types.log` |
| demo_check | `python3 -m prism demo-check` | 0 | } | `docs/verification/demo_check.log` |
| api_tests | `python3 -m pytest tests --ignore=tests/browser -q -p no:cacheprovider` | 0 | 81 passed in 20.16s | `docs/verification/api_tests.log` |
| failure_paths_repeat | `python3 -m pytest tests/test_changed_evidence.py tests/test_permissions.py tests/test_runs.py -q -p no:cacheprovider` | 0 | 29 passed in 9.70s | `docs/verification/failure_paths_repeat.log` |
| web_install | `npm --prefix frontend ci --no-audit --no-fund` | 0 | npm notice | `docs/verification/web_install.log` |
| web_build | `npm --prefix frontend run build` | 0 | ✓ built in 721ms | `docs/verification/web_build.log` |
| web_unit | `npm --prefix frontend test` | 0 |    Duration  327ms (transform 56ms, setup 0ms, collect 70ms, tests 104ms, environment 0ms, prepare 35ms) | `docs/verification/web_unit.log` |
| browser_tests | `python3 -m pytest tests/browser -q -p no:cacheprovider` | 0 | 24 passed in 55.73s | `docs/verification/browser_tests.log` |
| benchmark | `python3 scripts/benchmark.py` | 0 | stale: 0 of 10 | `docs/verification/benchmark.log` |
| export_docs | `python3 scripts/export_docs.py` | 0 | wrote docs/api/openapi.json and docs/verification/sample_trace.json | `docs/verification/export_docs.log` |
| matrix | `python3 scripts/matrix.py` | 0 | } | `docs/verification/matrix.log` |

- Finished (UTC): 2026-12-22T11:37:00Z
