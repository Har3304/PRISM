#!/usr/bin/env python3
"""Benchmark: does PRISM raise fewer irrelevant alerts than a raw page diff, without missing real changes?

  python scripts/benchmark.py            # writes docs/verification/benchmark_raw.json and docs/benchmark.md

Baseline  : raw page diff - alert whenever the captured page bytes differ (what a plain page monitor does).
Proposed  : PRISM pipeline (the same services the app uses) - alert only when a tracked pricing fact changed.
Both methods see the identical examples. Two sets are reported: `dev` (seed 7, looked at while writing the rules)
and `held_out` (seed 20261221, generated after the rules were written; one rule was later changed because of it - see the report).
Everything here is SYNTHETIC. No live pages, no model calls, no customer data.
"""
from __future__ import annotations

import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from generate_synthetic import generate  # noqa: E402

SETS = {"dev": (7, 120), "held_out": (20261221, 200)}
# What a correct description of each real change looks like. For the two hard kinds the right outcome is an honest
# "price could not be read" flag; describing them as a removed plan or a price change PRISM cannot quantify would be wrong.
EXPECTED_KIND = {"price_up": "price", "price_down": "price", "period_change": "billing_period", "plan_removed": "plan_removed",
                 "plan_added": "plan_added", "price_in_words": "price_unreadable", "from_price_no_period": "price_unreadable"}
QUANTIFIED = {"price_up", "price_down", "period_change", "plan_removed", "plan_added"}


def run_set(name: str, seed: int, n: int) -> dict:
    from prism import db
    from prism.models import Source, Workspace
    from prism.services import pipeline
    from prism.util import sha

    cases = generate(seed, n)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        db.init_engine(f"sqlite:///{(Path(tmp) / 'bench.db').as_posix()}")
        db.migrate()
        session = db.new_session()
        ws = Workspace(name="bench", kind="demo")
        session.add(ws)
        session.flush()
        for case in cases:
            src = Source(workspace_id=ws.id, competitor=f"{case['company']} {case['id']}", name=case["id"], kind="snapshot")
            session.add(src)
            session.flush()
            baseline_alert = sha(case["before"]) != sha(case["after"])
            pipeline.process_document(session, pipeline.stage_document(session, src, case["before"], "html", date(2026, 12, 1)))
            t0 = time.perf_counter()
            doc = pipeline.stage_document(session, src, case["after"], "html", date(2026, 12, 2))
            changes = pipeline.process_document(session, doc) if doc.status == "staged" else []
            ms = (time.perf_counter() - t0) * 1000
            prism_alert = any(c.classification == "material" for c in changes)
            kinds = {c.kind for c in changes if c.classification == "material"}
            described = prism_alert and case["material"] and EXPECTED_KIND[case["kind"]] in kinds
            rows.append({"id": case["id"], "kind": case["kind"], "truth_material": case["material"], "baseline_alert": baseline_alert,
                         "prism_alert": prism_alert, "prism_described_correctly": bool(described), "prism_changes": [f"{c.classification}:{c.kind}" for c in changes], "processing_ms": round(ms, 3)})
        session.commit()
        session.close()
        db.engine().dispose()

    def score(key: str) -> dict:
        tp = sum(1 for r in rows if r[key] and r["truth_material"])
        fp = sum(1 for r in rows if r[key] and not r["truth_material"])
        fn = sum(1 for r in rows if not r[key] and r["truth_material"])
        tn = sum(1 for r in rows if not r[key] and not r["truth_material"])
        return {"alerts": tp + fp, "true_positive": tp, "false_positive_irrelevant_alerts": fp, "false_negative_missed_changes": fn, "true_negative": tn,
                "precision": {"numerator": tp, "denominator": tp + fp, "value": (tp / (tp + fp)) if tp + fp else None},
                "recall": {"numerator": tp, "denominator": tp + fn, "value": (tp / (tp + fn)) if tp + fn else None}}

    real = [r for r in rows if r["truth_material"]]
    described = {"numerator": sum(r["prism_described_correctly"] for r in real), "denominator": len(real)}
    quantified = {"numerator": sum(1 for r in real if r["kind"] in QUANTIFIED and r["prism_described_correctly"]), "denominator": len(real)}
    by_kind: dict[str, dict] = {}
    for r in rows:
        k = by_kind.setdefault(r["kind"], {"n": 0, "material": r["truth_material"], "baseline_alerts": 0, "prism_alerts": 0})
        k["n"] += 1
        k["baseline_alerts"] += r["baseline_alert"]
        k["prism_alerts"] += r["prism_alert"]
    times = sorted(r["processing_ms"] for r in rows)
    return {"set": name, "seed": seed, "sample_size": n, "material_cases": sum(r["truth_material"] for r in rows),
            "baseline_raw_diff": score("baseline_alert"), "prism": score("prism_alert"),
            "prism_kind_correct": described, "prism_fully_quantified": quantified, "by_kind": dict(sorted(by_kind.items())),
            "processing_ms": {"unit": "milliseconds per capture (normalize+diff+analyze+skeptic, SQLite, this machine)",
                              "median": statistics.median(times), "p95": times[int(len(times) * 0.95) - 1], "max": times[-1]},
            "missed_by_prism": [r["id"] + ":" + r["kind"] for r in rows if r["truth_material"] and not r["prism_alert"]], "rows": rows}


def stale_claims() -> dict:
    """Stale-claim count after evidence is withdrawn. Counted on real records through the service layer."""
    from prism import db
    from prism.models import Briefing, Change, User, Workspace
    from prism.services import cards, demo, exposure, pipeline, runs

    n = 25
    with tempfile.TemporaryDirectory() as tmp:
        db.init_engine(f"sqlite:///{(Path(tmp) / 'stale.db').as_posix()}")
        db.migrate()
        s = db.new_session()
        user = User(email="bench@demo.invalid", display_name="bench", is_demo=True)
        s.add(user)
        s.flush()
        sources = []
        for i in range(n):
            ws = Workspace(name=f"w{i}", kind="demo")
            s.add(ws)
            s.flush()
            src = demo.seed(s, ws, user.id)
            run, _ = runs.create(s, ws, user.id, "process", {"source_id": src.id, "through": "card", "trigger": "manual"}, None)
            s.commit()
            runs.advance(s, run)
            ch = s.query(Change).filter_by(workspace_id=ws.id, classification="material").one()
            from prism.api.workspace import latest_card

            card = latest_card(s, ch.id)
            ap = cards.request_approval(s, card, user.id)
            cards.decide(s, ap, user.id, "approve", "bench")
            sources.append((ws, src))
            assert exposure.latest(s, ch.id) is not None
        s.commit()
        live_before = s.query(Briefing).filter_by(status="active").count()
        retract = sources[: n // 5 * 2]  # 10 of 25 sources are withdrawn
        for ws, src in retract:
            pipeline.retract_source(s, src, "benchmark retraction")
            cards.revalidate(s, ws.id)
        s.commit()
        still_live_on_retracted = sum(s.query(Briefing).filter_by(workspace_id=ws.id, status="active").count() for ws, _ in retract)
        out = {"approved_briefings": live_before, "sources_retracted": len(retract),
               "prism_stale_claims_still_visible": still_live_on_retracted,
               "baseline_without_invalidation_stale_claims": len(retract),
               "note": "The baseline figure is by construction (a system with no invalidation keeps every briefing); it is not a measurement of any product."}
        s.close()
        db.engine().dispose()
    return out


def main() -> None:
    results = {name: run_set(name, seed, n) for name, (seed, n) in SETS.items()}
    stale = stale_claims()
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip() or "uncommitted"
    except OSError:
        commit = "unknown"
    meta = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "python": sys.version.split()[0], "platform": platform.platform(),
            "commit": commit, "data": "synthetic (scripts/generate_synthetic.py)", "live_calls": 0, "replayed_responses": 0,
            "configuration": {"normalizer_version": "1", "baseline": "sha256(page) differs => alert", "proposed": "material change recorded => alert"}}
    out_dir = ROOT / "docs" / "verification"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "benchmark_raw.json").write_text(json.dumps({"meta": meta, "sets": results, "stale_claims": stale}, indent=1), encoding="utf-8")

    def frac(d: dict) -> str:
        return "n/a (0 alerts)" if d["value"] is None else f"{d['numerator']}/{d['denominator']} = {d['value'] * 100:.1f}%"

    lines = ["# Benchmark: material-change alerts vs a raw page diff", "",
             f"Generated {meta['generated_at']} on {meta['platform']}, Python {meta['python']}, working tree `{meta['commit']}`.", "",
             "**All data is synthetic.** Pages come from `scripts/generate_synthetic.py`. There were 0 live page fetches, 0 model calls and 0 replayed model responses. "
             "These numbers describe behaviour on generated pages only; they say nothing about real competitor sites or about any other product.", "",
             "- **Baseline**: raw page diff - alert when the page bytes differ.",
             "- **Proposed**: PRISM - alert only when a tracked pricing fact changed (same services as the app).",
             "- Both methods saw identical examples. `dev` was visible while the rules were written. `held_out` uses a different seed and was generated after the rules were written; "
             "one rule was then changed because of what it showed (see *Regressions and limits*), so it is no longer fully untouched.", ""]
    for name, r in results.items():
        b, p = r["baseline_raw_diff"], r["prism"]
        lines += [f"## Set `{name}` - seed {r['seed']}, sample size {r['sample_size']} page pairs ({r['material_cases']} with a real pricing change)", "",
                  "| Metric (unit) | Raw page diff | PRISM |", "|---|---|---|",
                  f"| Alerts raised (count) | {b['alerts']} | {p['alerts']} |",
                  f"| Material-change precision (true alerts / alerts) | {frac(b['precision'])} | {frac(p['precision'])} |",
                  f"| Recall (true alerts / real changes) | {frac(b['recall'])} | {frac(p['recall'])} |",
                  f"| Irrelevant notifications (count) | {b['false_positive_irrelevant_alerts']} | {p['false_positive_irrelevant_alerts']} |",
                  f"| Real changes missed (count) | {b['false_negative_missed_changes']} | {p['false_negative_missed_changes']} |",
                  f"| Real changes given the right kind (count / real changes) | not applicable (a raw diff does not classify) | {r['prism_kind_correct']['numerator']}/{r['prism_kind_correct']['denominator']} |",
                  f"| Real changes fully quantified, old and new value read (count / real changes) | 0/{r['prism_fully_quantified']['denominator']} | {r['prism_fully_quantified']['numerator']}/{r['prism_fully_quantified']['denominator']} |", "",
                  f"Processing time per capture: median {r['processing_ms']['median']:.2f} ms, p95 {r['processing_ms']['p95']:.2f} ms, max {r['processing_ms']['max']:.2f} ms "
                  "(local SQLite; this is compute time, not end-to-end alert delay).", "",
                  "| Edit kind | Real pricing change? | Cases | Raw-diff alerts | PRISM alerts |", "|---|---|---|---|---|"]
        lines += [f"| {k} | {'yes' if v['material'] else 'no'} | {v['n']} | {v['baseline_alerts']} | {v['prism_alerts']} |" for k, v in r["by_kind"].items()]
        lines += ["", f"Missed by PRISM: {len(r['missed_by_prism'])} case(s).", ""]
    lines += ["## Regressions and limits (reported, not hidden)", "",
              "- **PRISM cannot quantify every real change.** A price written in words (\"twenty-five dollars\") or without a billing period (\"from $25 per seat\") is not extracted. "
              "PRISM still alerts, labelled *price could not be read*, and refuses to draft a briefing until a person corrects the fact; it shows no growth figure for these. "
              "See the *fully quantified* row: that is the share of real changes where PRISM produced numbers without human help.",
              "- An earlier version of the analyst reported these two kinds as *plan removed*, which was wrong. The benchmark exposed it; the rule was changed and the `dev` and `held_out` numbers above are from after that fix. "
              "Because the fix was made after seeing held-out results for these two kinds, treat the *right kind* figure for them as dev-quality evidence, not held-out.",
              "- A page whose only difference is whitespace or markup produces no alert and no cosmetic entry in PRISM when the extracted text is identical; the raw diff alerts.",
              "- **Alert delay was not measured end to end.** With uploaded captures the delay is whenever someone uploads; with scheduled fetching it is bounded below by the fetch interval (minimum 15 minutes, default policy 60). "
              "Only per-capture processing time is measured above. Result: inconclusive for alert delay.", "",
              "## Stale claims after evidence is withdrawn", "",
              f"{stale['approved_briefings']} briefings were approved through the service layer, then {stale['sources_retracted']} sources were retracted. "
              f"Briefings still visible to sales on retracted sources: **{stale['prism_stale_claims_still_visible']}** (unit: count). "
              f"A system without invalidation would by construction keep all {stale['baseline_without_invalidation_stale_claims']}; that comparison is definitional, not a measurement of another product.", "",
              "## What this does and does not support", "",
              "Supported on synthetic pages: PRISM raises far fewer irrelevant alerts than a raw diff, and withdraws briefings when their source is retracted. "
              "Not supported: any claim about real competitor pages, about time saved, about revenue, or about Crayon, Klue or any other vendor - none of them was tested.", "",
              "Raw per-case results: `docs/verification/benchmark_raw.json`. Reproduce: `python scripts/benchmark.py`."]
    (ROOT / "docs" / "benchmark.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for name, r in results.items():
        print(name, "baseline", frac(r["baseline_raw_diff"]["precision"]), "| prism precision", frac(r["prism"]["precision"]), "recall", frac(r["prism"]["recall"]))
    print("stale:", stale["prism_stale_claims_still_visible"], "of", stale["sources_retracted"])


if __name__ == "__main__":
    main()
