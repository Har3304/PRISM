"""Calculated results: price growth and deal exposure. Decimal arithmetic only; no rounding here.

Exposure = combined value of open deals that reference the changed competitor plan.
It is NOT a forecast of lost revenue and this module never produces one.
"""
from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Change, Deal, Exposure, Fact, Source, Workspace
from ..util import dstr, sha
from .normalize import MONTHS_PER
from .pipeline import DomainError

LOSS_NOTE = ("Exposure is the combined value of open deals that reference the changed plan. "
             "It is not a prediction of lost revenue; no loss has been estimated.")


class Assumptions(BaseModel):
    """Editable, human-owned inputs to the exposure calculation."""

    model_config = ConfigDict(extra="forbid")
    stages: list[str] = Field(default_factory=lambda: ["open"], max_length=5)
    match_region: bool = True
    overrides: dict[str, str] = Field(default_factory=dict)  # deal external_id -> include | exclude

    def normalized(self) -> dict:
        for v in self.overrides.values():
            if v not in ("include", "exclude"):
                raise DomainError("override must be 'include' or 'exclude'")
        for s in self.stages:
            if s not in ("open", "won", "lost"):
                raise DomainError("stage must be open, won or lost")
        return {"stages": sorted(set(self.stages)), "match_region": self.match_region,
                "overrides": dict(sorted(self.overrides.items()))}


def _fact_view(f: Fact | None) -> dict | None:
    if f is None:
        return None
    return {"id": f.id, "amount": dstr(f.amount), "currency": f.currency, "billing_unit": f.billing_unit,
            "billing_period": f.billing_period, "status": f.status, "kind": f.kind, "valid_from": str(f.valid_from)}


def growth(before: Fact | None, after: Fact | None) -> dict:
    """Price growth on a per-unit, per-month basis. Undefined (not zero, not infinite) when the base is zero."""
    out: dict = {"before": _fact_view(before), "after": _fact_view(after), "basis": None, "delta": None, "pct": None,
                 "pct_defined": False, "note": None, "billing_period_changed": False}
    if before is None or after is None:
        out["note"] = "no before/after pair; growth not applicable"
        return out
    if before.currency != after.currency:
        out["note"] = "currencies differ; no conversion is performed, growth not computed"
        return out
    b = before.amount / Decimal(MONTHS_PER[before.billing_period])
    a = after.amount / Decimal(MONTHS_PER[after.billing_period])
    out["basis"] = f"{after.currency} per {after.billing_unit} per month"
    out["before_monthly"], out["after_monthly"] = dstr(b), dstr(a)
    out["delta"] = dstr(a - b)
    out["billing_period_changed"] = before.billing_period != after.billing_period
    if b == 0:
        out["note"] = "base price is zero; percentage change is undefined"
        return out
    out["pct"] = dstr((a - b) / b * Decimal(100))
    out["pct_defined"] = True
    if out["billing_period_changed"]:
        out["note"] = f"billing period changed ({before.billing_period} -> {after.billing_period}); compared per month"
    return out


def _deals(db: Session, change: Change) -> list[Deal]:
    return list(db.scalars(select(Deal).where(
        Deal.workspace_id == change.workspace_id, func.lower(Deal.competitor) == change.competitor.lower()
    ).order_by(Deal.external_id)))


def inputs(db: Session, change: Change, assumptions: dict) -> dict:
    """Everything the result depends on. Its hash binds exposures, cards and approvals to their evidence."""
    ws = db.get(Workspace, change.workspace_id)
    source = db.get(Source, change.source_id)
    assert ws is not None and source is not None
    return {
        "change": {"id": change.id, "kind": change.kind, "plan": change.plan, "region": change.region,
                   "status": change.status, "active": change.active},
        "source_status": source.status,
        "before": _fact_view(db.get(Fact, change.before_fact_id) if change.before_fact_id else None),
        "after": _fact_view(db.get(Fact, change.after_fact_id) if change.after_fact_id else None),
        "deals": [{"external_id": d.external_id, "plan": d.plan, "region": d.region, "amount": dstr(d.amount),
                   "currency": d.currency, "stage": d.stage, "segment": d.segment} for d in _deals(db, change)],
        "assumptions": assumptions,
        "currency": ws.currency,
    }


def input_hash(db: Session, change: Change, assumptions: dict) -> str:
    return sha(inputs(db, change, assumptions))


def calculate(db: Session, change: Change, assumptions: Assumptions) -> tuple[dict, str, dict]:
    """Pure calculation over stored records -> (result, input_hash, normalized assumptions). Persists nothing."""
    source = db.get(Source, change.source_id)
    ws = db.get(Workspace, change.workspace_id)
    assert source is not None and ws is not None
    if source.status == "retracted":
        raise DomainError("source is retracted; there is no valid price evidence to compute exposure from", 409)
    if change.status != "active" or not change.active:
        raise DomainError("change is no longer valid", 409)
    if change.classification != "material":
        raise DomainError("cosmetic changes have no deal exposure", 422)
    norm = assumptions.normalized()
    before = db.get(Fact, change.before_fact_id) if change.before_fact_id else None
    after = db.get(Fact, change.after_fact_id) if change.after_fact_id else None
    rows: list[dict] = []
    total = Decimal(0)
    by_segment: dict[str, Decimal] = {}
    plan = (change.plan or "").lower()
    for d in _deals(db, change):
        decision, reason, by = "include", "open deal references the changed plan", "rule"
        if d.plan.lower() != plan:
            decision, reason = "exclude", f"deal references plan '{d.plan}', not '{change.plan}'"
        elif d.stage not in norm["stages"]:
            decision, reason = "exclude", f"stage '{d.stage}' is outside the selected stages"
        elif d.currency != ws.currency:
            decision, reason = "exclude", f"deal currency {d.currency} differs from workspace currency {ws.currency}; no conversion performed"
        elif norm["match_region"] and "global" not in (d.region, change.region) and d.region != change.region:
            decision, reason = "exclude", f"deal region '{d.region}' is outside the change region '{change.region}'"
        override = norm["overrides"].get(d.external_id)
        if override and override != decision:
            if override == "include" and d.currency != ws.currency:
                reason = "human include ignored: currency differs and no conversion is performed"
            else:
                decision, reason, by = override, f"human override ({override})", "human"
        if decision == "include":
            total += d.amount
            by_segment[d.segment or "unsegmented"] = by_segment.get(d.segment or "unsegmented", Decimal(0)) + d.amount
        rows.append({"deal_id": d.id, "external_id": d.external_id, "name": d.name, "segment": d.segment, "plan": d.plan,
                     "region": d.region, "stage": d.stage, "amount": dstr(d.amount), "currency": d.currency,
                     "owner": d.owner, "decision": decision, "reason": reason, "decided_by": by})
    result = {
        "change_id": change.id, "competitor": change.competitor, "plan": change.plan, "kind": change.kind,
        "growth": growth(before, after), "deals": rows, "exposure_total": dstr(total), "currency": ws.currency,
        "applicable_count": sum(1 for r in rows if r["decision"] == "include"),
        "by_segment": {k: dstr(v) for k, v in sorted(by_segment.items())},
        "loss_forecast": None, "loss_forecast_note": LOSS_NOTE,
    }
    return result, input_hash(db, change, norm), norm


def compute(db: Session, change: Change, assumptions: Assumptions, user_id: str | None, run_id: str | None = None) -> Exposure:
    result, digest, norm = calculate(db, change, assumptions)
    for old in db.scalars(select(Exposure).where(Exposure.change_id == change.id, Exposure.status == "valid")):
        if old.input_hash == digest:
            return old  # identical inputs: idempotent
        old.status = "superseded"
        old.invalid_reason = "recomputed with different inputs"
    exp = Exposure(workspace_id=change.workspace_id, change_id=change.id, run_id=run_id, assumptions=norm,
                   result=result, input_hash=digest, created_by=user_id)
    db.add(exp)
    db.flush()
    return exp


def latest(db: Session, change_id: str) -> Exposure | None:
    return db.scalars(select(Exposure).where(Exposure.change_id == change_id).order_by(Exposure.created_at.desc(), Exposure.id).limit(1)).first()
