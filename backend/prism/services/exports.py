"""Exports. Spreadsheet cells are neutralised against formula injection; presenter exports carry approved text only."""
from __future__ import annotations

import csv
import io

from sqlalchemy.orm import Session

from ..clock import iso, now
from ..models import Briefing, Card, Change, Exposure, Source

_FORMULA = ("=", "+", "-", "@", "\t", "\r", "\n")


def safe_cell(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA) else text


def change_bundle(db: Session, change: Change, exp: Exposure | None, card: Card | None) -> dict:
    """Internal decision record: inputs, assumption, calculated result, hashes. Marked by kind of value."""
    source = db.get(Source, change.source_id)
    return {
        "format": "prism.decision/1", "exported_at": iso(now()),
        "observed": {"source": {"id": source.id if source else None, "name": source.name if source else None, "status": source.status if source else None},
                     "change": {"id": change.id, "classification": change.classification, "kind": change.kind, "competitor": change.competitor,
                                "plan": change.plan, "region": change.region, "effective_date": str(change.effective_date), "status": change.status,
                                "before_passage": change.before_passage, "after_passage": change.after_passage, "reason": change.reason}},
        "human_inputs": {"assumptions": exp.assumptions if exp else None},
        "calculated": ({"status": exp.status, "invalid_reason": exp.invalid_reason, "input_hash": exp.input_hash, **exp.result} if exp else None),
        "card": ({"id": card.id, "status": card.status, "origin": card.origin, "title": card.title, "invalid_reason": card.invalid_reason,
                  "expires_at": iso(card.expires_at), "review_deadline": iso(card.review_deadline), "talking_points": card.body["talking_points"]} if card else None),
        "notice": "Exposure is not a loss forecast. Nothing in this file has been sent to anyone by PRISM.",
    }


def deals_csv(exp: Exposure) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["external_id", "name", "segment", "plan", "region", "stage", "amount", "currency", "decision", "decided_by", "reason"])
    for d in exp.result["deals"]:
        w.writerow([safe_cell(d[k]) for k in ("external_id", "name", "segment", "plan", "region", "stage", "amount", "currency", "decision", "decided_by", "reason")])
    w.writerow([])
    w.writerow(["exposure_total", safe_cell(exp.result["exposure_total"]), exp.result["currency"], "status", exp.status])
    w.writerow(["note", safe_cell(exp.result["loss_forecast_note"])])
    return out.getvalue()


def _md(text) -> str:
    return str(text).replace("\r", " ").replace("\n", " ").replace("<", "&lt;").replace(">", "&gt;")


def briefing_markdown(b: Briefing) -> str:
    c = b.content
    lines = [f"# {_md(c['title'])}", "", f"Approved {iso(b.approved_at)} - expires {iso(b.expires_at)}", ""]
    for s in c["statements"]:
        srcs = "; ".join(f"{_md(n)}, dated {_md(d)}" for n, d in s["sources"])
        lines.append(f"- {_md(s['text'])} _(Source: {srcs})_")
    lines += ["", "Internal use by the sales team. Not sent automatically."]
    return "\n".join(lines) + "\n"
