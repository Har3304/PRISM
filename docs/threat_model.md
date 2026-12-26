# Threat model

A readiness note for a prototype, not a security certification. No penetration test or third-party review has been done.

## Assets
Deal records (names, values, owners), draft and approved sales language, competitor captures, provider API keys (server environment only), session tokens.

## Trust boundaries
1. Browser <-> API (bearer token).
2. Workspace <-> workspace (tenant boundary).
3. Internal roles <-> sales role (redaction boundary at the presenter endpoints).
4. PRISM <-> imported content (pages, notes, CSV) - untrusted.
5. PRISM <-> model provider - untrusted output, and an outbound data flow.
6. PRISM <-> the public web when fetching.

## Threats and controls

| # | Threat | Control | Evidence | Residual risk |
|---|---|---|---|---|
| 1 | Reading another tenant's data by guessing a URL or id | Every workspace route uses `need()`; every record is loaded with `owned()`; non-members get 404 | `tests/test_permissions.py` | A new route written without these helpers would be open; there is no automated check that all routes use them |
| 2 | Sales role reading deals or drafts | Presenter endpoints read only `briefings`, built by `briefing_content()`; all other routes exclude the role | `test_sales_role_sees_only_approved_language` | Approved text is written by people; they could type a deal name into a talking point |
| 3 | Stale or tampered approval | Approval bound to input hash, expiry and reviewer; rechecked at decision time | `tests/test_changed_evidence.py` | Self-approval is allowed by default policy (single-user workspaces); set `allow_self_approval=false` |
| 4 | Script injection through a captured page | Parser drops script/style/attributes; React escapes text; CSP `script-src 'self'` plus one hashed inline script | `test_hostile_page_content_is_inert`, browser CSP test | `style-src 'unsafe-inline'` is allowed (theme variables are set inline) |
| 5 | Prompt injection in captured content | Page text never reaches the model: tools return structured fields only. Model output is validated (tool allowlist, argument allowlist) and its answer is checked by a deterministic verifier | `tests/test_ask.py` | Competitor and plan names do reach the model; a hostile plan name could carry text. The verifier limits the effect to wording |
| 6 | Formula injection in spreadsheet export | Cells starting with `= + - @` or control characters are prefixed with `'` | `test_hostile_page_content_is_inert` | None known |
| 7 | Resource exhaustion by large or malformed input | 2 MB request cap, 1 MB document cap, 5,000 CSV rows, 2,000 passages, 2,000 chars per passage; regexes are linear in practice | `test_malformed_and_oversized_uploads_are_refused`, `test_parser_bounds_and_malformed_html` | No per-user request rate limit except on login, register and the demo entry |
| 8 | Server-side request forgery through fetching | https only, host allowlist per workspace, private/loopback addresses refused, redirects not followed, size limit | `test_fetch_guards_allowlist_and_rate_limit` | DNS rebinding between check and request is not prevented. The live fetch path is unverified |
| 9 | Collecting sources without permission | Fetching is off in offline mode; allowlist is empty by default; robots.txt honoured; minimum interval | as above | PRISM cannot know whether an operator is licensed to collect a source |
| 10 | Leaking provider keys | Keys only in server environment; never returned by the API; traces and audit detail pass through `sanitize()` | `test_secrets_are_redacted_from_traces` | A key pasted into a free-text field by a user would be stored |
| 11 | Sending customer data to a model unintentionally | Off by default: needs non-offline mode **and** a configured provider **and** `allow_model_data_sharing=true`; tools omit deal names and owners | `test_assisted_mode_without_provider_or_authorisation_is_reported_honestly` | Deal ids, values, plan and segment names are sent when authorised |
| 12 | Runaway model cost | Per-run token and cost ceilings, bounded retries, cooldown, max 6 tool calls | `test_stop_condition_and_budget` | Unknown prices cannot be capped by cost, only by tokens |
| 13 | Session theft | Random 256-bit tokens stored hashed; 72 h expiry; token in `sessionStorage` | `test_expired_session_is_rejected` | A token in `sessionStorage` is readable by any script that runs on the page; there is no refresh or device binding |
| 14 | Weak password storage | scrypt with per-user salt; minimum length 10 | `test_login_and_logout` | No lockout, MFA or breached-password check |
| 15 | Error messages leaking internals | Unhandled errors return `internal error`; failed run steps record the exception type only | `test_failed_step_is_recorded_and_retryable` | None known |

## Retention
- Originals, facts, cards, approvals and audit entries are kept until the workspace is deleted. **There is no automatic purge** and no workspace-delete endpoint.
- Demo workspaces accumulate; `POST /demo/reset` clears one, nothing clears abandoned ones.
- Auth tokens expire after 72 hours but expired rows are not removed.
- Logs: the application logs to stdout; request bodies are not logged.

## Not addressed
TLS termination (run behind a reverse proxy), backups, multi-process deployment (the rate limiter, cooldowns and run threads are per process), audit-log tamper resistance.
