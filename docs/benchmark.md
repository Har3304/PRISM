# Benchmark: material-change alerts vs a raw page diff

Generated 2026-12-22T11:38:24+00:00 on Linux-6.18.44-fc-v4990-x86_64-with-glibc2.39, Python 3.13.18, working tree `uncommitted`.

**All data is synthetic.** Pages come from `scripts/generate_synthetic.py`. There were 0 live page fetches, 0 model calls and 0 replayed model responses. These numbers describe behaviour on generated pages only; they say nothing about real competitor sites or about any other product.

- **Baseline**: raw page diff - alert when the page bytes differ.
- **Proposed**: PRISM - alert only when a tracked pricing fact changed (same services as the app).
- Both methods saw identical examples. `dev` was visible while the rules were written. `held_out` uses a different seed and was generated after the rules were written; one rule was then changed because of what it showed (see *Regressions and limits*), so it is no longer fully untouched.

## Set `dev` - seed 7, sample size 120 page pairs (66 with a real pricing change)

| Metric (unit) | Raw page diff | PRISM |
|---|---|---|
| Alerts raised (count) | 120 | 66 |
| Material-change precision (true alerts / alerts) | 66/120 = 55.0% | 66/66 = 100.0% |
| Recall (true alerts / real changes) | 66/66 = 100.0% | 66/66 = 100.0% |
| Irrelevant notifications (count) | 54 | 0 |
| Real changes missed (count) | 0 | 0 |
| Real changes given the right kind (count / real changes) | not applicable (a raw diff does not classify) | 66/66 |
| Real changes fully quantified, old and new value read (count / real changes) | 0/66 | 48/66 |

Processing time per capture: median 4.35 ms, p95 5.05 ms, max 9.00 ms (local SQLite; this is compute time, not end-to-end alert delay).

| Edit kind | Real pricing change? | Cases | Raw-diff alerts | PRISM alerts |
|---|---|---|---|---|
| copy_edit | no | 6 | 6 | 0 |
| copyright_year | no | 12 | 12 | 0 |
| footer_edit | no | 7 | 7 | 0 |
| from_price_no_period | yes | 6 | 6 | 6 |
| nav_edit | no | 14 | 14 | 0 |
| period_change | yes | 13 | 13 | 13 |
| plan_added | yes | 10 | 10 | 10 |
| plan_removed | yes | 4 | 4 | 4 |
| price_down | yes | 6 | 6 | 6 |
| price_in_words | yes | 12 | 12 | 12 |
| price_up | yes | 15 | 15 | 15 |
| promo_banner | no | 10 | 10 | 0 |
| whitespace | no | 5 | 5 | 0 |

Missed by PRISM: 0 case(s).

## Set `held_out` - seed 20261221, sample size 200 page pairs (121 with a real pricing change)

| Metric (unit) | Raw page diff | PRISM |
|---|---|---|
| Alerts raised (count) | 200 | 121 |
| Material-change precision (true alerts / alerts) | 121/200 = 60.5% | 121/121 = 100.0% |
| Recall (true alerts / real changes) | 121/121 = 100.0% | 121/121 = 100.0% |
| Irrelevant notifications (count) | 79 | 0 |
| Real changes missed (count) | 0 | 0 |
| Real changes given the right kind (count / real changes) | not applicable (a raw diff does not classify) | 121/121 |
| Real changes fully quantified, old and new value read (count / real changes) | 0/121 | 72/121 |

Processing time per capture: median 4.29 ms, p95 5.31 ms, max 10.40 ms (local SQLite; this is compute time, not end-to-end alert delay).

| Edit kind | Real pricing change? | Cases | Raw-diff alerts | PRISM alerts |
|---|---|---|---|---|
| copy_edit | no | 15 | 15 | 0 |
| copyright_year | no | 11 | 11 | 0 |
| footer_edit | no | 15 | 15 | 0 |
| from_price_no_period | yes | 20 | 20 | 20 |
| nav_edit | no | 15 | 15 | 0 |
| period_change | yes | 19 | 19 | 19 |
| plan_added | yes | 8 | 8 | 8 |
| plan_removed | yes | 13 | 13 | 13 |
| price_down | yes | 17 | 17 | 17 |
| price_in_words | yes | 29 | 29 | 29 |
| price_up | yes | 15 | 15 | 15 |
| promo_banner | no | 12 | 12 | 0 |
| whitespace | no | 11 | 11 | 0 |

Missed by PRISM: 0 case(s).

## Regressions and limits (reported, not hidden)

- **PRISM cannot quantify every real change.** A price written in words ("twenty-five dollars") or without a billing period ("from $25 per seat") is not extracted. PRISM still alerts, labelled *price could not be read*, and refuses to draft a briefing until a person corrects the fact; it shows no growth figure for these. See the *fully quantified* row: that is the share of real changes where PRISM produced numbers without human help.
- An earlier version of the analyst reported these two kinds as *plan removed*, which was wrong. The benchmark exposed it; the rule was changed and the `dev` and `held_out` numbers above are from after that fix. Because the fix was made after seeing held-out results for these two kinds, treat the *right kind* figure for them as dev-quality evidence, not held-out.
- A page whose only difference is whitespace or markup produces no alert and no cosmetic entry in PRISM when the extracted text is identical; the raw diff alerts.
- **Alert delay was not measured end to end.** With uploaded captures the delay is whenever someone uploads; with scheduled fetching it is bounded below by the fetch interval (minimum 15 minutes, default policy 60). Only per-capture processing time is measured above. Result: inconclusive for alert delay.

## Stale claims after evidence is withdrawn

25 briefings were approved through the service layer, then 10 sources were retracted. Briefings still visible to sales on retracted sources: **0** (unit: count). A system without invalidation would by construction keep all 10; that comparison is definitional, not a measurement of another product.

## What this does and does not support

Supported on synthetic pages: PRISM raises far fewer irrelevant alerts than a raw diff, and withdraws briefings when their source is retracted. Not supported: any claim about real competitor pages, about time saved, about revenue, or about Crayon, Klue or any other vendor - none of them was tested.

Raw per-case results: `docs/verification/benchmark_raw.json`. Reproduce: `python scripts/benchmark.py`.
