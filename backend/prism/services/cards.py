"""Sales editor, approvals, expiry and invalidation.

Nothing in this module sends or publishes anything. Approved language is only readable through the
presenter endpoints and explicit exports.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import iso, now
from ..models import (
    Approval,
    Briefing,
    Card,
    Change,
    Exposure,
    Fact,
    PendingAction,
    RawDocument,
    Snapshot,
    Source,
    Workspace,
)
from ..util import sha
from . import exposure as exposure_svc
from .pipeline import DomainError

DEFAULT_POLICY = {
    "card_ttl_days": 30,
    "review_deadline_days": 7,
    "approval_ttl_hours": 72,
    "allow_self_approval": True,
    "automation_allowlist": ["compute_exposure", "draft_card"],
    "fetch_allow_hosts": [],
    "min_fetch_interval_minutes": 60,
    "allow_model_data_sharing": False,
}
AUTOMATABLE = {"compute_exposure", "draft_card"}  # internal + reversible. Approval can never be automated.
OPEN_CARD = ("draft", "pending_review", "approved")


def policy(ws: Workspace) -> dict:
    return {**DEFAULT_POLICY, **(ws.policy or {})}


def _citation(db: Session, fact: Fact | None, label: str) -> dict | None:
    if fact is None:
        return None
    snap = db.get(Snapshot, fact.snapshot_id)
    source = db.get(Source, fact.source_id)
    doc = db.get(RawDocument, snap.raw_document_id) if snap else None
    quote = next((p["text"] for p in (snap.passages if snap else []) if p["i"] == fact.passage_index), "")
    return {"label": label, "fact_id": fact.id, "source_id": fact.source_id, "source_name": source.name if source else "",
            "snapshot_id": fact.snapshot_id, "snapshot_version": snap.version if snap else None,
            "passage_index": fact.passage_index, "quote": quote[:300],
            "source_date": str(doc.effective_date) if doc else None, "captured_at": iso(doc.captured_at) if doc else None,
            "fact_kind": fact.kind}


def _money(cur: str, amount: str) -> str:
    return f"{cur} {amount}"


def compose(db: Session, change: Change, exp: Exposure) -> tuple[str, dict]:
    """Deterministic template. States only what the cited facts say - no opinions about the competitor."""
    g = exp.result["growth"]
    before = db.get(Fact, change.before_fact_id) if change.before_fact_id else None
    after = db.get(Fact, change.after_fact_id) if change.after_fact_id else None
    cites = [c for c in (_citation(db, after, "new value"), _citation(db, before, "previous value")) if c]
    points: list[dict] = []
    comp, plan = change.competitor, change.plan
    if change.kind == "price_unreadable":
        raise DomainError("the new price could not be read from the page; correct the fact in Sources before drafting a briefing", 409)
    if change.kind == "plan_removed" and before:
        title = f"{comp}: {plan} plan no longer listed"
        points.append({"text": f"{comp} no longer lists the {plan} plan. It was last listed at {_money(before.currency, g['before']['amount'])} per {before.billing_unit} per {before.billing_period}.", "citations": cites})
    elif change.kind == "plan_added" and after:
        title = f"{comp}: new {plan} plan"
        points.append({"text": f"{comp} now lists a {plan} plan at {_money(after.currency, g['after']['amount'])} per {after.billing_unit} per {after.billing_period}.", "citations": cites})
    elif before and after:
        if g["pct_defined"]:
            pct = g["pct"]
            direction = "increased" if not pct.startswith("-") and pct != "0" else ("decreased" if pct.startswith("-") else "is unchanged per month")
            sign = "" if pct.startswith("-") else "+"
            title = f"{comp} {plan} plan {direction} ({sign}{pct}%)"
            tail = f" ({sign}{pct}% on a per-month basis)"
        else:
            title = f"{comp} {plan} plan price changed"
            tail = " (percentage change undefined: " + (g["note"] or "") + ")"
        points.append({"text": f"{comp} lists the {plan} plan at {_money(after.currency, g['after']['amount'])} per {after.billing_unit} per {after.billing_period}, previously {_money(before.currency, g['before']['amount'])} per {before.billing_unit} per {before.billing_period}{tail}.", "citations": cites})
        if g["billing_period_changed"]:
            points.append({"text": f"The billing period changed from {before.billing_period} to {after.billing_period}. Per month this is {g['before_monthly']} before and {g['after_monthly']} after.", "citations": cites})
    else:
        raise DomainError("change has no facts to cite")
    src_date = cites[0]["source_date"] if cites else None
    points.append({"text": f"This applies to the {plan} plan in region '{change.region}'. Source dated {src_date}. Confirm the current price at the cited source before quoting it to a customer.", "citations": cites[:1]})
    included = [d for d in exp.result["deals"] if d["decision"] == "include"]
    internal = [
        f"{len(included)} open deal(s) reference this plan: {', '.join(d['external_id'] for d in included) or 'none'}. "
        f"Combined value {exp.result['currency']} {exp.result['exposure_total']}.",
        exposure_svc.LOSS_NOTE,
    ]
    for c in (change.skeptic or {}).get("checks", []):
        if c["status"] != "pass":
            internal.append(f"Skeptic {c['status']}: {c['name']} - {c['detail']}")
    return title, {"talking_points": points, "internal_notes": internal}


def card_hash(card_title: str, body: dict, exposure_hash: str) -> str:
    return sha({"title": card_title, "points": body["talking_points"], "exposure": exposure_hash})


def draft(db: Session, change: Change, exp: Exposure, owner_id: str | None, origin: str = "rule") -> Card:
    """Sales editor step: an expiring draft with citations, owner and review deadline."""
    if exp.status != "valid":
        raise DomainError("exposure is not valid; recompute it first", 409)
    ws = db.get(Workspace, change.workspace_id)
    assert ws is not None
    pol = policy(ws)
    title, body = compose(db, change, exp)
    for old in db.scalars(select(Card).where(Card.change_id == change.id, Card.status.in_(OPEN_CARD))):
        if old.exposure_id == exp.id:
            return old
        _invalidate_card(db, old, "superseded by a new draft")
    t = now()
    card = Card(workspace_id=change.workspace_id, change_id=change.id, exposure_id=exp.id, title=title, body=body, origin=origin,
                owner_id=owner_id, review_deadline=t + timedelta(days=pol["review_deadline_days"]),
                expires_at=t + timedelta(days=pol["card_ttl_days"]), input_hash=card_hash(title, body, exp.input_hash))
    db.add(card)
    db.flush()
    return card


def edit(db: Session, card: Card, title: str | None, points: list[dict] | None) -> Card:
    """Human edit of the language. Every statement must keep a citation that the draft already carried."""
    if card.status not in ("draft", "pending_review"):
        raise DomainError("only a draft or pending card can be edited", 409)
    allowed = {c["fact_id"]: c for p in card.body["talking_points"] for c in p["citations"]}
    body = dict(card.body)
    if points is not None:
        new_points = []
        for p in points:
            text = (p.get("text") or "").strip()
            ids = p.get("citation_fact_ids") or []
            if not text:
                raise DomainError("a talking point cannot be empty")
            if not ids or any(i not in allowed for i in ids):
                raise DomainError("every talking point must cite evidence already attached to this card")
            new_points.append({"text": text[:600], "citations": [allowed[i] for i in ids]})
        if not new_points:
            raise DomainError("a card needs at least one talking point")
        body["talking_points"] = new_points
    if title is not None:
        if not title.strip():
            raise DomainError("title cannot be empty")
        card.title = title.strip()[:200]
    card.body = body
    exp = db.get(Exposure, card.exposure_id)
    assert exp is not None
    card.input_hash = card_hash(card.title, body, exp.input_hash)
    card.updated_at = now()
    n = _invalidate_approvals(db, card, "card text changed after the approval request")
    if n and card.status == "pending_review":
        card.status = "draft"
    db.flush()
    return card


def request_approval(db: Session, card: Card, user_id: str) -> Approval:
    if card.status != "draft":
        raise DomainError(f"card is '{card.status}'; only a draft can be sent for review", 409)
    ws = db.get(Workspace, card.workspace_id)
    assert ws is not None
    ap = Approval(workspace_id=card.workspace_id, card_id=card.id, input_hash=card.input_hash, requested_by=user_id,
                  expires_at=now() + timedelta(hours=policy(ws)["approval_ttl_hours"]))
    card.status = "pending_review"
    db.add(ap)
    db.flush()
    return ap


def decide(db: Session, ap: Approval, reviewer_id: str, decision: str, note: str) -> Approval:
    """Human decision. Valid only for the exact inputs the request was bound to, before it expires."""
    card = db.get(Card, ap.card_id)
    ws = db.get(Workspace, ap.workspace_id)
    assert card is not None and ws is not None
    revalidate(db, ws.id)
    expire_due(db, ws.id)
    if ap.status != "pending":
        raise DomainError(f"approval is '{ap.status}' and can no longer be decided", 409)
    if ap.input_hash != card.input_hash:
        ap.status = "invalidated"
        ap.note = "inputs changed after the request"
        db.flush()
        raise DomainError("approval is stale: the card or its evidence changed after the request", 409)
    if decision not in ("approve", "reject"):
        raise DomainError("decision must be approve or reject")
    if reviewer_id == ap.requested_by and not policy(ws)["allow_self_approval"]:
        raise DomainError("workspace policy requires a second person to approve", 403)
    ap.reviewer_id, ap.decided_at, ap.note = reviewer_id, now(), note[:500]
    if decision == "reject":
        ap.status = "rejected"
        card.status = "draft"
    else:
        ap.status = "approved"
        card.status = "approved"
        db.add(Briefing(workspace_id=card.workspace_id, card_id=card.id, approval_id=ap.id, expires_at=card.expires_at,
                        content=briefing_content(db, card)))
    db.flush()
    return ap


def briefing_content(db: Session, card: Card) -> dict:
    """The redaction boundary: only approved statements and their source dates leave this function."""
    change = db.get(Change, card.change_id)
    assert change is not None
    return {
        "title": card.title, "competitor": change.competitor, "plan": change.plan,
        "statements": [{"text": p["text"], "sources": sorted({(c["source_name"], c["source_date"]) for c in p["citations"]})}
                       for p in card.body["talking_points"]],
    }


def _invalidate_approvals(db: Session, card: Card, reason: str) -> int:
    n = 0
    for ap in db.scalars(select(Approval).where(Approval.card_id == card.id, Approval.status == "pending")):
        ap.status, ap.note = "invalidated", reason[:500]
        n += 1
    return n


def _invalidate_card(db: Session, card: Card, reason: str) -> None:
    card.status, card.invalid_reason = "invalid", reason[:300]
    _invalidate_approvals(db, card, reason)
    for b in db.scalars(select(Briefing).where(Briefing.card_id == card.id, Briefing.status == "active")):
        b.status, b.invalid_reason = "invalid", reason[:300]


def revalidate(db: Session, ws_id: str) -> dict:
    """Recheck every live derived record against its evidence. Call after any change to facts, sources or deals."""
    counts = {"exposures": 0, "cards": 0, "pending_actions": 0}
    for exp in db.scalars(select(Exposure).where(Exposure.workspace_id == ws_id, Exposure.status == "valid")):
        change = db.get(Change, exp.change_id)
        source = db.get(Source, change.source_id) if change else None
        reason = None
        if change is None or source is None:
            reason = "evidence removed"
        elif source.status == "retracted":
            reason = "source retracted"
        elif not change.active or change.status != "active":
            reason = "change superseded by a correction or reprocessing"
        elif exposure_svc.input_hash(db, change, exp.assumptions) != exp.input_hash:
            reason = "inputs changed since the calculation"
        if reason:
            exp.status, exp.invalid_reason = "invalid", reason
            counts["exposures"] += 1
    db.flush()
    for card in db.scalars(select(Card).where(Card.workspace_id == ws_id, Card.status.in_(OPEN_CARD))):
        cexp = db.get(Exposure, card.exposure_id)
        if cexp is None or cexp.status != "valid":
            _invalidate_card(db, card, (cexp.invalid_reason if cexp else None) or "exposure no longer valid")
            counts["cards"] += 1
    for pa in db.scalars(select(PendingAction).where(PendingAction.workspace_id == ws_id, PendingAction.status == "pending")):
        change = db.get(Change, pa.change_id)
        ok = change is not None and change.active and change.status == "active"
        if ok:
            assert change is not None
            ok = exposure_svc.input_hash(db, change, pa.preview.get("assumptions", exposure_svc.Assumptions().normalized())) == pa.input_hash
        if not ok:
            pa.status = "invalidated"
            counts["pending_actions"] += 1
    db.flush()
    return counts


def expire_due(db: Session, ws_id: str) -> int:
    """Outdated messaging expires on its own: cards past `expires_at`, their briefings, and overdue approval requests."""
    t = now()
    n = 0
    for card in db.scalars(select(Card).where(Card.workspace_id == ws_id, Card.status.in_(OPEN_CARD), Card.expires_at <= t)):
        card.status, card.invalid_reason = "expired", "expiry date reached"
        _invalidate_approvals(db, card, "card expired")
        n += 1
    for b in db.scalars(select(Briefing).where(Briefing.workspace_id == ws_id, Briefing.status == "active", Briefing.expires_at <= t)):
        b.status, b.invalid_reason = "expired", "expiry date reached"
    for ap in db.scalars(select(Approval).where(Approval.workspace_id == ws_id, Approval.status == "pending", Approval.expires_at <= t)):
        ap.status, ap.note = "expired", "approval request expired"
        owner = db.get(Card, ap.card_id)
        if owner and owner.status == "pending_review":
            owner.status = "draft"
    db.flush()
    return n


# ---------------------------------------------------------------- pending actions (assisted / bounded)
def propose(db: Session, change: Change, action: str, origin: str = "rule") -> PendingAction:
    """Preview of an internal step: what would be written, and how it differs from the current state."""
    if action not in AUTOMATABLE:
        raise DomainError("unknown action")
    prior = exposure_svc.latest(db, change.id)
    assumptions = exposure_svc.Assumptions(**(prior.assumptions if prior else {}))
    result, digest, norm = exposure_svc.calculate(db, change, assumptions)
    preview: dict = {"assumptions": norm, "exposure_total": result["exposure_total"], "applicable_count": result["applicable_count"],
                     "currency": result["currency"]}
    if prior and prior.status == "valid":
        before_ids = {d["external_id"] for d in prior.result["deals"] if d["decision"] == "include"}
        after_ids = {d["external_id"] for d in result["deals"] if d["decision"] == "include"}
        preview["diff"] = {"previous_total": prior.result["exposure_total"], "added": sorted(after_ids - before_ids),
                           "removed": sorted(before_ids - after_ids)}
    else:
        preview["diff"] = {"previous_total": None, "added": sorted(d["external_id"] for d in result["deals"] if d["decision"] == "include"), "removed": []}
    for old in db.scalars(select(PendingAction).where(PendingAction.change_id == change.id, PendingAction.action == action, PendingAction.status == "pending")):
        if old.input_hash == digest:
            return old
        old.status = "invalidated"
    pa = PendingAction(workspace_id=change.workspace_id, action=action, change_id=change.id, origin=origin, input_hash=digest, preview=preview)
    db.add(pa)
    db.flush()
    return pa


def apply_action(db: Session, pa: PendingAction, actor: str, user_id: str | None) -> dict:
    """Apply a previewed step only if its evidence is unchanged since the preview."""
    revalidate(db, pa.workspace_id)
    if pa.status != "pending":
        raise DomainError(f"action is '{pa.status}'", 409)
    change = db.get(Change, pa.change_id)
    assert change is not None
    exp = exposure_svc.compute(db, change, exposure_svc.Assumptions(**pa.preview["assumptions"]), user_id)
    out: dict = {"exposure_id": exp.id}
    if pa.action == "draft_card":
        out["card_id"] = draft(db, change, exp, user_id).id
    pa.status, pa.applied_by = "applied", actor
    db.flush()
    return out


def recheck_mode(db: Session, ws: Workspace) -> dict:
    """On a mode switch: keep validated work, recheck pending actions, and in bounded mode apply allowlisted ones."""
    counts = revalidate(db, ws.id)
    applied = 0
    if ws.mode == "bounded":
        allow = set(policy(ws)["automation_allowlist"]) & AUTOMATABLE
        for pa in list(db.scalars(select(PendingAction).where(PendingAction.workspace_id == ws.id, PendingAction.status == "pending"))):
            if pa.action in allow:
                apply_action(db, pa, "bounded-automation", None)
                applied += 1
    return {**counts, "auto_applied": applied}
