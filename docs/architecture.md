# Scope, architecture and data contracts

## Scope

PRISM answers one question for a product marketer: *a competitor page changed - does that change what sales should say?*

In scope: capture intake (upload, paste, optional scheduled fetch), noise-aware diffing, classification into cosmetic or material,
deal exposure for a material pricing change, a cited briefing draft, human approval, a redacted presenter view, automatic expiry and
invalidation, exports, an evidence-first Ask panel, and a six-preset appearance studio.

Out of scope: CRM connectors (deals arrive by CSV), win/loss analysis, any forecast of lost revenue, sending messages, non-pricing facts
(features, packaging text) as tracked facts, currency conversion.

## Architecture

```mermaid
flowchart LR
  subgraph Browser["React + TypeScript (frontend/)"]
    UI["Market signals / Deal exposure / Sales briefing\nSources, Runs, Review, Settings, Presenter"]
    Theme["Appearance studio\n(tokens.ts -> CSS variables)"]
  end
  subgraph API["FastAPI (backend/prism/api)"]
    Auth["auth + need(role) + owned(record)"]
    Routes["workspace.py / review.py"]
  end
  subgraph Engine["Services (backend/prism/services) - deterministic"]
    W["watcher: normalize, diff"]
    A["analyst: classify, exposure"]
    S["skeptic: scope, corroboration"]
    E["sales editor: cited draft"]
    Inv["revalidate / expire_due"]
    Runs["runs: steps, checkpoints, events"]
    Ask["ask: planner -> tools -> verifier"]
  end
  LLM["llm/provider.py\nHugging Face / Groq / Ollama\n(optional, off by default)"]
  DB[("SQLite or PostgreSQL\nvia SQLAlchemy + Alembic")]
  UI -->|"JSON + SSE, bearer token"| Auth --> Routes --> Engine
  W --> A --> S --> E
  Engine --> DB
  Ask -.->|"assisted mode only, if authorised"| LLM
  Inv --> DB
```

Request path: every `/api/w/{workspace}` route depends on `need(*roles)` (membership and role) and loads records through `owned()`
(workspace-scoped lookup). Non-members receive 404; wrong role receives 403.

Pipeline for one staged capture: `normalize -> diff -> analyze -> skeptic`, then (per source) `exposure -> card`.
Each step commits together with its checkpoint. A run can be stepped, cancelled, resumed after failure or after a process restart.

## Kinds of value (the typed boundary)

| Kind | Where it lives | Who writes it |
|---|---|---|
| Observed fact | `raw_documents` (verbatim original), `snapshots`, `facts(kind='observed')` | Watcher, from a capture |
| Calculated result | `changes`, `exposures` | Analyst code (Decimal arithmetic) |
| Model suggestion | `run_events(origin='model' or 'replay')`, `pending_actions(origin='model')` | Planner; always verified or previewed |
| Human decision | `approvals`, `facts(kind='human_correction')`, assumption overrides, `audit_log` | A signed-in person |

## Data contracts (schema version 1, migration `0001`)

| Table | Key | Required fields | Units / notes |
|---|---|---|---|
| `workspaces` | `id` | `name`, `kind` (fresh, demo), `mode` (offline, assisted, bounded), `currency` | `policy` JSON overrides defaults in `services/cards.DEFAULT_POLICY` |
| `sources` | `id` | `competitor`, `name`, `kind`, `region`, `status` | `generation` = active derived generation; `retracted_at`/`retract_reason` |
| `raw_documents` | `id`; unique (`source_id`, `version`) | `content`, `sha256`, `content_type`, `effective_date`, `captured_at` | Original, never rewritten; `status` staged, processed, duplicate |
| `snapshots` | `id` | `raw_document_id`, `normalizer_version`, `passages` | Transformation of one original; `diff` = hunks vs previous snapshot; `rejected` = unparsed price mentions with reasons |
| `facts` | `id`; natural key (`source_id`, `plan`, `region`, `valid_from`) | `currency`, `amount`, `billing_unit`, `billing_period`, `valid_from`, `passage_index` | `amount` is exact decimal text, in `currency` per `billing_unit` per `billing_period`. Validity interval `[valid_from, valid_to)`; `valid_to` null = current. Derived from: `snapshot_id` + `passage_index` |
| `changes` | `id` | `classification`, `kind`, `to_snapshot_id`, `reason`, `effective_date` | Derived from `before_fact_id`/`after_fact_id` and the snapshot diff; `cluster_key` groups the same announcement across sources |
| `deals` | `id`; unique (`workspace_id`, `external_id`) | `competitor`, `plan`, `amount`, `currency`, `stage` | `amount` in `currency`; no conversion is ever performed |
| `exposures` | `id` | `change_id`, `assumptions`, `result`, `input_hash` | Derived from the change, its facts, the source status, all deals of that competitor and the assumption; `input_hash` is the SHA-256 of exactly those inputs |
| `cards` | `id` | `change_id`, `exposure_id`, `body`, `status`, `review_deadline`, `expires_at`, `input_hash` | `input_hash` = hash(title, talking points, exposure hash) |
| `approvals` | `id` | `card_id`, `action`, `input_hash`, `requested_by`, `expires_at`, `status` | Valid only while `input_hash` equals the card's current hash and before `expires_at` |
| `briefings` | `id` | `card_id`, `approval_id`, `content`, `expires_at` | The only table the presenter endpoints read |
| `pending_actions` | `id` | `action`, `change_id`, `origin`, `input_hash`, `preview` | A previewed internal step |
| `runs`, `run_events` | `id`; unique (`run_id`, `seq`) | `kind`, `status`, `params`, `checkpoint` | Events are ordered by `seq`; clients resume with `after=seq` |
| `audit_log` | `id` | `action`, `subject`, `actor_kind` | Who did what; detail is sanitized |

Growth is computed per billing unit **per month** (`amount / months in period`), so a monthly-to-annual switch is comparable.
If the base is zero the percentage is undefined and reported as such. Rounding happens only in the browser.

## API contract

`docs/api/openapi.json` (generated). Request bodies are strict Pydantic models (`backend/prism/schemas.py`, unknown fields rejected).
Responses are JSON objects without declared schemas - a known gap (R-62).

| Concern | Endpoint(s) |
|---|---|
| Intake | `POST /sources`, `/sources/{id}/documents`, `/imports/deals/preview`, `/imports/{id}/commit` |
| Validation / preview | `POST /sources/{id}/documents/preview`, `/changes/{id}/exposure/preview`, `/changes/{id}/actions` |
| Execution | `POST /runs` (header `Idempotency-Key`), `/runs/{id}/advance`, `/runs/{id}/resume` |
| Progress | `GET /runs/{id}`, `/runs/{id}/events` (SSE, `?after=` or `Last-Event-ID`), `/runs/{id}/trace` |
| Cancellation | `POST /runs/{id}/cancel` |
| Review | `POST /cards/{id}/request-approval`, `/approvals/{id}/decide` |
| Replay / reprocessing | `POST /sources/{id}/reprocess`, `/sources/{id}/generation`, `/demo/reset` |
| Export | `GET /changes/{id}/export.json`, `/export.csv`, `/presenter/briefings/{id}/export.md` |
