# Buyer pilot plan

Purpose: find out whether the workflow helps one product-marketing team, using thresholds agreed **before** the pilot starts.
Every number below is a **target to agree on, not an observed result**. No pilot has been run.

## Setup (week 0)
- One team, one competitor set (3-5 competitors), their public pricing pages, 4 weeks.
- Deals exported weekly from the CRM as CSV (no connector exists).
- Operating mode: assisted, fetching only pages the buyer confirms it may collect; no model provider unless the buyer authorises data sharing.
- Baseline, measured in the same 4 weeks: the page-change alerts the team already receives (or a plain page monitor on the same URLs).

## Measures and proposed thresholds

| Measure | Definition | Proposed threshold |
|---|---|---|
| Material-change precision | Alerts a marketer marks "worth a look" / alerts raised | PRISM >= 80%, and at least 20 points above the baseline on the same pages |
| Missed changes | Real pricing changes found by the baseline or by hand that PRISM did not raise | 0 missed silently; unreadable prices must appear as "could not be read" |
| Irrelevant notifications | Alerts marked "not worth a look", per week | At most half of the baseline's count |
| Stale claims | Approved briefings still visible after their source was corrected or withdrawn, checked weekly | 0 |
| Time to approved briefing | From capture to approval for material changes | Agree a target with the team after week 1; record, do not pre-commit |

## Stop conditions
- Any briefing found visible to sales with wrong or withdrawn evidence: stop and investigate.
- Precision below the baseline after two weeks: stop.

## What the pilot cannot show
Revenue impact, win-rate impact, or anything about other vendors' products.

## Integrations a pilot would need that are not built or not verified
CRM connector (not built), single sign-on (not built), PostgreSQL (unverified), live page fetching (unverified), a model provider (unverified).
