# Competitive starting point

Scope: only the workflow PRISM implements (a competitor change -> which deals reference it -> a cited, expiring briefing).
This file separates four things: public vendor evidence, features observed there, PRISM's proposed difference, and benchmark results.

**No hands-on test of either product was performed.** Nothing below is a performance claim about Crayon or Klue, and nothing
here should be read as "they cannot do X": a capability not mentioned on a page may exist elsewhere.

## 1. Public vendor evidence

| Vendor page | URL | Retrieved | How |
|---|---|---|---|
| Crayon Sparks | https://www.crayon.co/sparks | 2026-12-21 08:59 UTC (stored copy) | Automated web fetch that returned a summary of the page, not the full text |
| Klue AI | https://klue.com/ai | 2026-12-21 | Same method |

These are marketing pages. They are product descriptions, not independent evaluations. Vendor documentation behind a login was not consulted.

## 2. Observed on those pages (paraphrased)

**Crayon Sparks**
- Positioned as an AI agent for competitive research, analysis and enablement.
- Draws on external competitor data and internal sources such as call recordings, messaging tools and win/loss notes.
- Creates, updates and distributes battlecard content; flags outdated content and suggests updates.
- Delivers to chat and email tools on a schedule and shares assets into sales tools including a CRM.
- Says insights are routed according to each seller's active deals.
- The page states usage figures for the feature; they are the vendor's own numbers and are not repeated here as fact.
- Not found on the page: an approval or review step, content expiry dates, how citations work, release or preview limits.

**Klue AI**
- Monitors web sources, review sites, win-loss interviews, call recordings and internal documents continuously.
- Describes competitor profiles refreshed every 24 hours and battlecards that update daily.
- Lets users ask questions from chat, the CRM or the product, and says live deal data is cross-referenced with battlecard content.
- Includes win-loss features (an AI interviewer and generated win/loss stories).
- Calls answers sourced and insights verified, without detail on the mechanism.
- An "Ask Klue (Beta)" waitlist form is the only preview marker seen.
- Not found on the page: noise filtering, a review workflow, content expiry.

## 3. Overlap - stated plainly

Comparable functionality exists in both products for most of what PRISM does:

| PRISM capability | Crayon page | Klue page |
|---|---|---|
| Detect competitor changes | Described | Described |
| Keep battlecards current | Described (suggest updates, flag outdated content) | Described (daily updates) |
| Use deal context | Described (routing by seller's active deals) | Described (cross-referencing live deal data) |
| Sourced answers / citations | Not described on the page | Claimed, mechanism not described |
| Human approval before sales sees text | Not described on the page | Not described on the page |
| Automatic withdrawal when a source is retracted | Not described on the page | Not described on the page |
| A number for "value of open deals that reference the changed plan", kept separate from any loss forecast | Not described on the page | Not described on the page |

"Not described on the page" is a statement about two marketing pages on one day. It is **unverified** whether the products do these things.

## 4. Where PRISM proposes a measurable workflow difference

PRISM is far narrower than either product. Its proposed difference is not "more intelligence" but three properties that can be tested:

1. **Arithmetic and evidence are deterministic.** Growth and exposure are computed in code from stored facts; a model never produces a figure.
2. **Approval is bound to its evidence.** A briefing is approved for a specific hash of facts, deals, assumption and wording. Change any of them, or retract the source, and the card, the briefing and pending approvals are withdrawn.
3. **Exposure is never shown as loss**, and nothing is sent to anyone automatically.

Whether these matter to buyers is an open question. No customer has been asked. There is no demand evidence.

## 5. Benchmark results

See `docs/benchmark.md`. The only baseline tested is a raw page diff on synthetic pages. Neither competitor appears in any benchmark.

## 6. Comparison protocol (not yet run against any vendor)

To compare under comparable conditions, give each product the same inputs and record what it shows:

1. Inputs: the three captures and three deals from `spec/ACCEPTANCE_CASE.json` (a footer edit, then Team 20 -> 25 per seat per month; deals of 4,000 and 6,000 on Team and 8,000 on Solo).
2. Record, for each product: (a) alerts raised for the footer edit; (b) alerts raised for the price change; (c) whether the 25% figure is shown and where it comes from;
   (d) which deals are listed as affected and whether the 8,000 deal is excluded; (e) whether any loss figure is shown; (f) what happens to the battlecard when the source capture is deleted or marked wrong, and how long it takes.
3. PRISM's results for this protocol are reproducible with `python -m prism demo-check` and `python -m pytest tests/test_acceptance.py tests/test_changed_evidence.py`.
4. Status for Crayon: **not run** (no access). Status for Klue: **not run** (no access).
