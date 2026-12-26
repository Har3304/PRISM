# STATUS

Last updated: 2026-12-22 (end of the initial build session).

## State
Prototype. Offline demo works end to end through UI, API and export on Linux. See COMPLETION_REPORT.md for the evidence and the gaps.

## Completed
- Domain engine: capture intake, noise-aware diff, cosmetic/material classification, skeptic checks, duplicate clustering, corrections, reversible reprocessing, retraction.
- Exposure calculation (Decimal), cited briefing drafts, approvals bound to input hash and expiry, automatic expiry and invalidation, presenter redaction.
- Durable runs: step-through, cancel, checkpoint/resume, interruption recovery, idempotency key, SSE with resume by sequence.
- Ask panel: rule planner (offline), model planner behind an adapter, deterministic verifier, preview-before-change.
- Three operating modes, policy settings, members and roles, audit log.
- Web app: Market signals, Deal exposure, Sales briefing, Sources, Runs, Review, Settings, Presenter; appearance studio with six presets x light/dark.
- Tests: 81 API/domain, 24 browser, 31 token/contrast. Benchmark on synthetic pages. Docs and verification logs.
- GitHub push scripts (`push_to_github.sh`, `push_to_github.bat`).

## Open risks (most important first)
1. Assisted mode has never run against a live model (R-80, R-84, R-60).
2. Live page fetching has never run (R-11, R-22).
3. Windows, Docker, PostgreSQL and CI are unexecuted (R-59, R-70, R-58).
4. Self-audited only (R-85).
5. Responses have no declared schemas (R-62); no data purge (R-66); no CRM connector (R-32).

## Resume
```bash
scripts/setup.sh && source .venv/bin/activate && scripts/verify.sh   # confirm the baseline first: expect every line "exit 0"
```

## Continuation prompt (first unverified critical item)
> In this repository, verify requirement R-80 (PRISM-03, assisted investigation) against a live model. Read `docs/requirements.json` (R-80, R-84, R-60) and
> `backend/prism/services/ask.py`. With credentials supplied in an untracked `.env` (`PRISM_LLM_PROVIDER`, `PRISM_LLM_MODEL`, `PRISM_LLM_API_KEY`), start the server,
> open a demo workspace, run the replay, set mode to assisted and `allow_model_data_sharing` to true, then ask "Which deals depend on the new Team price?" before and after
> retracting the source. Save both run traces to `docs/verification/live_assisted_*.json` with provider, model, token usage and cost (or "unknown"). Report whether the
> tool sequence differed between the runs and whether the verifier challenged anything. Do not print the key. Stay under the configured cost ceiling. Update
> `docs/requirements.json`, rerun `python scripts/matrix.py`, and correct COMPLETION_REPORT.md. If the provider's endpoint or response shape differs from
> `backend/prism/llm/provider.py`, fix the adapter and add a test.
