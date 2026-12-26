# PRISM - competitive intelligence

**The decision:** a competitor changed their pricing page. Does that change what your sales team should say this week?

PRISM separates real pricing changes from page noise, shows which open deals reference the changed plan and what they are worth together,
and drafts a cited briefing that expires on its own. A person approves it before sales sees it. If the evidence is retracted, the card,
the briefing and any pending approval are withdrawn. Exposure is shown as exposure - never as a predicted loss - and nothing is sent to anyone.

![Market signals view from the running demo: a +25% seat price change, 2 applicable deals, $10,000 exposure, with the before and after text](docs/screenshots/flow-01-market-signals.png)

*Screenshot taken by the automated browser test from the running application (synthetic demo data).*

**Status: prototype, demo-ready in offline mode.** Read [COMPLETION_REPORT.md](COMPLETION_REPORT.md) before relying on anything; it lists what was and was not verified.

## One-command demo

| System | Command |
|---|---|
| Linux / macOS | `scripts/demo.sh` |
| Windows 11 (PowerShell) | `scripts\demo.ps1` *(written, not yet run on Windows)* |
| Docker | `docker compose up --build` *(written, not yet run)* |

Then open <http://127.0.0.1:8000> and press **Open the demo**. Needs Python 3.11+ and Node.js 18+. No API keys, no accounts, no network after install.

In the demo: press **Step** to walk through two staged captures of a fictional competitor's pricing page (a footer edit, then Team 20 -> 25 per seat per month),
or **Run all**. Then try **Deal exposure**, **Sales briefing**, **Present**, and retract the source under **Sources**. A 90-second walkthrough is in [docs/demo_script.md](docs/demo_script.md).

Check the scenario without a browser: `python -m prism demo-check` (after `scripts/setup.sh`, inside `.venv`).

## Measured outcome

On **synthetic** page pairs (seed 20261221, 200 pairs, 121 with a real pricing change), compared with a raw page diff on the same pairs:

| | Raw page diff | PRISM |
|---|---|---|
| Alerts raised | 200 | 121 |
| Alerts that were real pricing changes | 121/200 = 60.5% | 121/121 = 100% |
| Irrelevant alerts | 79 | 0 |
| Real changes PRISM could fully quantify without a person | - | 72/121 |

After approving 25 briefings and retracting 10 of their sources, 0 briefings on retracted sources were still visible.

These are results on generated pages only. They are not evidence about real competitor sites, time saved, revenue, or any other product. Details, limits and raw data: [docs/benchmark.md](docs/benchmark.md).

## Limitations you should know first

- **No live model has ever run.** Assisted mode (a model choosing lookups in the Ask panel) is exercised only with a mocked transport and hand-written scripted replies. With no provider configured, Ask uses a fixed rule planner and says so.
- **No live page has ever been fetched.** Scheduled collection is implemented with guards (allowlist, robots.txt, minimum interval) but only tested with an injected fetcher.
- **Linux only so far.** Windows scripts, the Docker image, PostgreSQL and the CI workflow are written but have not been executed.
- **Pricing facts only**, in the form "`<plan>` ... `<currency><amount>` per seat per month/quarter/year". Prices in words or without a period are flagged as "could not be read" for a person to correct.
- **Deals come from CSV.** There is no CRM connector, no SSO, no currency conversion, no automatic data purge.
- **Self-audited.** No independent review has been done, and neither competitor named in the brief was tested hands-on.

## What is in the box

| Path | What |
|---|---|
| `backend/prism/` | FastAPI app, SQLAlchemy models, services (pipeline, exposure, cards, runs, ask), provider adapter |
| `backend/migrations/` | Alembic migrations (the only way the schema is created) |
| `frontend/` | React + TypeScript app, six-preset appearance studio |
| `tests/` | API and domain tests; `tests/browser/` real-browser tests that also write `docs/screenshots/` |
| `scripts/` | `setup`, `demo`, `verify.sh`, `benchmark.py`, `generate_synthetic.py`, `matrix.py`, `export_docs.py` |
| `docs/` | Architecture and data contracts, requirements matrix, threat model, competition notes, benchmark, pilot plan, demo script, API schema, verification logs |
| `spec/` | The original brief, acceptance case and reference images this was built from |

## Everyday commands

```bash
scripts/setup.sh                          # once: venv, dependencies, web build, database
source .venv/bin/activate
python -m prism serve                     # http://127.0.0.1:8000  (API docs at /docs)
python -m pytest tests --ignore=tests/browser -q      # API and domain tests
python -m pytest tests/browser -q         # browser tests (needs Chrome: python -m playwright install chromium)
npm --prefix frontend test                # theme token and contrast tests
scripts/verify.sh                         # everything, with raw logs in docs/verification/
python scripts/benchmark.py               # regenerate docs/benchmark.md
```

Reset the demo: **Reset demo** on the Market signals page, or `POST /api/w/{workspace}/demo/reset`.
Export: **Deal exposure -> Decision record (JSON) / Deal table (CSV)**; **Present -> Download** for approved wording.

## Configuration

Copy `.env.example` to `.env`. Everything is optional. `.env` is git-ignored; keys stay on the server and are never sent to the browser.
To try assisted mode, set `PRISM_LLM_PROVIDER` (`huggingface`, `groq` or `ollama`), `PRISM_LLM_MODEL` and a key, switch the workspace to *Assisted* in Settings,
and tick *Authorise sending workspace records to the configured model*. That path is unverified - see the report.

## Putting this on GitHub

1. On github.com, create a new repository: **empty** (no README, no licence) and **private**.
2. Unzip, then in the `PRISM` folder run one command:
   - Windows: `push_to_github.bat https://github.com/<you>/<repository>.git`
   - Linux / macOS: `./push_to_github.sh https://github.com/<you>/<repository>.git`
3. When GitHub asks for a password, give a **personal access token**, not your account password.

The script initialises git if needed, commits everything that is not git-ignored (so not `.env`, databases, `node_modules` or build output), and pushes to `main`. Running it again later pushes your new changes.
