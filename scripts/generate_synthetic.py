#!/usr/bin/env python3
"""Synthetic data generator (deterministic for a given seed).

  python scripts/generate_synthetic.py --seed 7 --cases 40 --out data/synthetic      # labelled before/after page pairs + deals.csv

Everything it writes is fictional. Each case is a pair of competitor pricing pages with a ground-truth label
saying whether a tracked pricing fact really changed, and which kind of edit was applied.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

COMPANIES = ["Northwind Desk", "Lumen Board", "Kestrel CRM", "Opal Forms", "Tidewater HQ"]
PLANS = ["Solo", "Team", "Business"]
FOOTERS = ["Built in Portland.", "Now hiring - see careers.", "Status: all systems normal.", "Follow our changelog.", "Made with care."]
COPY = ["All plans include email support.", "Cancel any time.", "Trusted by teams of every size.", "New: calendar sync for every plan.", "Annual plans include onboarding."]
# kind -> (is the change material?, expected to be detected by the rule-based extractor?)
KINDS = {
    "footer_edit": False, "nav_edit": False, "copy_edit": False, "copyright_year": False, "promo_banner": False, "whitespace": False,
    "price_up": True, "price_down": True, "period_change": True, "plan_removed": True, "plan_added": True,
    # hard cases, included on purpose so the benchmark shows where the rules fall short:
    "price_in_words": True,       # "twenty-five dollars" - not parsed by the extractor
    "from_price_no_period": True,  # "from $25 per seat" - no billing period, rejected as ambiguous
}


def render(company: str, prices: dict, period: dict, footer: str, copy: str, nav: list[str], year: int = 2026, banner: str = "",
           words: dict | None = None, loose: dict | None = None, pad: str = "") -> str:
    rows = []
    for plan, price in prices.items():
        if words and plan in words:
            cell = f"{words[plan]} dollars per seat per month"
        elif loose and plan in loose:
            cell = f"from ${price} per seat"
        else:
            cell = f"${price} per seat / {period[plan]}"
        rows.append(f"<tr><td>{plan}</td><td>{cell}</td></tr>{pad}")
    return (f"<!doctype html><html><head><title>{company} pricing</title></head><body>{pad}"
            f"<nav>{' '.join(f'<a>{n}</a>' for n in nav)}</nav>{('<aside>' + banner + '</aside>') if banner else ''}"
            f"<main><h1>Plans and pricing</h1><table><tr><th>Plan</th><th>Price</th></tr>{''.join(rows)}</table><p>{copy}</p></main>"
            f"<footer>{footer} &copy; {year} {company}</footer></body></html>")


WORDS = {20: "twenty", 25: "twenty-five", 30: "thirty", 12: "twelve", 15: "fifteen", 40: "forty", 50: "fifty", 9: "nine", 60: "sixty"}


def make_case(rng: random.Random, i: int) -> dict:
    company = rng.choice(COMPANIES)
    prices = {p: rng.choice([9, 12, 15, 20, 25, 30, 40, 50]) for p in PLANS}
    period = {p: "month" for p in PLANS}
    base = dict(company=company, prices=dict(prices), period=dict(period), footer=rng.choice(FOOTERS), copy=rng.choice(COPY), nav=["Home", "Pricing", "Docs"])
    after = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in base.items()}
    kind = rng.choice(list(KINDS))
    plan = rng.choice(PLANS)
    if kind == "footer_edit":
        after["footer"] = rng.choice([f for f in FOOTERS if f != base["footer"]])
    elif kind == "nav_edit":
        after["nav"] = ["Home", "Pricing", "Docs", "Blog"]
    elif kind == "copy_edit":
        after["copy"] = rng.choice([c for c in COPY if c != base["copy"]])
    elif kind == "copyright_year":
        after["year"] = 2027
    elif kind == "promo_banner":
        after["banner"] = "Save $50 on annual plans this week!"
    elif kind == "whitespace":
        after["pad"] = "\n   "
    elif kind == "price_up":
        after["prices"][plan] = prices[plan] + rng.choice([1, 3, 5, 10])
    elif kind == "price_down":
        after["prices"][plan] = max(1, prices[plan] - rng.choice([1, 2, 4]))
    elif kind == "period_change":
        after["period"][plan] = "year"
        after["prices"][plan] = prices[plan] * rng.choice([10, 12])
    elif kind == "plan_removed":
        del after["prices"][plan]
    elif kind == "plan_added":
        after["prices"]["Enterprise"] = 60
        after["period"]["Enterprise"] = "month"
    elif kind == "price_in_words":
        new = rng.choice([v for v in WORDS if v != prices[plan]])
        after["prices"][plan] = new
        after["words"] = {plan: WORDS[new]}
    elif kind == "from_price_no_period":
        after["prices"][plan] = prices[plan] + 5
        after["loose"] = {plan: True}
    return {"id": f"case-{i:03d}", "company": company, "kind": kind, "material": KINDS[kind], "plan": plan,
            "before": render(**base), "after": render(**after)}


def generate(seed: int, n: int) -> list[dict]:
    rng = random.Random(seed)
    return [make_case(rng, i) for i in range(n)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--cases", type=int, default=40)
    ap.add_argument("--out", type=Path, default=Path("data/synthetic"))
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cases = generate(args.seed, args.cases)
    (args.out / "cases.json").write_text(json.dumps(cases, indent=1), encoding="utf-8")
    rng = random.Random(args.seed + 1)
    with (args.out / "deals.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["external_id", "name", "competitor", "plan", "segment", "region", "amount", "currency", "stage", "owner"])
        for i in range(1, 31):
            w.writerow([f"S{i:03d}", f"Synthetic deal {i}", rng.choice(COMPANIES), rng.choice(PLANS), rng.choice(["Small business", "Mid-market", "Enterprise"]),
                        "global", rng.choice([1500, 4000, 6000, 8000, 12000, 25000]), "USD", rng.choice(["open", "open", "open", "won", "lost"]), "Synthetic seller"])
    print(f"wrote {len(cases)} cases and 30 deals to {args.out} (seed {args.seed})")


if __name__ == "__main__":
    main()
