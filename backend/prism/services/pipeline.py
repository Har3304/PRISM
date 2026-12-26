"""Domain engine: originals -> snapshots -> facts -> changes (watcher, analyst, skeptic).

Every function here is deterministic and runs identically for demo and real workspaces.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import now
from ..models import Change, Deal, Fact, RawDocument, Snapshot, Source
from ..util import dstr, sha
from .normalize import MONTHS_PER, NORMALIZER_VERSION, diff_passages, extract_facts, to_passages


class DomainError(Exception):
    """Expected, user-correctable failure. `code` becomes the HTTP status."""

    def __init__(self, message: str, code: int = 422):
        super().__init__(message)
        self.message = message
        self.code = code


# ---------------------------------------------------------------- intake
def preview_document(content: str, content_type: str) -> dict:
    """Ingestion preview: what would be stored, without storing anything."""
    passages = to_passages(content, content_type)
    facts, rejected = extract_facts(passages)
    return {
        "normalizer_version": NORMALIZER_VERSION,
        "sha256": sha(content),
        "passages": [p.as_dict() for p in passages],
        "noise_passages": sum(1 for p in passages if p.region == "noise"),
        "facts": [
            {"plan": f.plan, "currency": f.currency, "amount": dstr(f.amount), "billing_unit": f.billing_unit,
             "billing_period": f.billing_period, "passage_index": f.passage_index}
            for f in facts
        ],
        "rejected": rejected,
    }


def stage_document(db: Session, source: Source, content: str, content_type: str, effective_date: date | None,
                   captured_at: datetime | None = None, origin: str = "upload") -> RawDocument:
    if source.status == "retracted":
        raise DomainError("source is retracted; restore it before adding captures", 409)
    if content_type not in ("html", "text"):
        raise DomainError("content_type must be 'html' or 'text'")
    if not content.strip():
        raise DomainError("document is empty")
    digest = sha(content)
    last = db.scalars(
        select(RawDocument).where(RawDocument.source_id == source.id).order_by(RawDocument.version.desc()).limit(1)
    ).first()
    version = (last.version + 1) if last else 1
    captured = captured_at or now()
    doc = RawDocument(
        workspace_id=source.workspace_id, source_id=source.id, version=version, sha256=digest, content=content,
        content_type=content_type, captured_at=captured, effective_date=effective_date or captured.date(),
        origin=origin, status="duplicate" if last is not None and last.sha256 == digest else "staged",
    )
    db.add(doc)
    db.flush()
    return doc


def staged_documents(db: Session, source: Source) -> list[RawDocument]:
    return list(db.scalars(
        select(RawDocument).where(RawDocument.source_id == source.id, RawDocument.status == "staged").order_by(RawDocument.version)
    ))


# ---------------------------------------------------------------- watcher
def _prev_snapshot(db: Session, source: Source, version: int) -> Snapshot | None:
    return db.scalars(
        select(Snapshot).where(Snapshot.source_id == source.id, Snapshot.active.is_(True), Snapshot.version < version)
        .order_by(Snapshot.version.desc()).limit(1)
    ).first()


def normalize_document(db: Session, doc: RawDocument, source: Source) -> Snapshot:
    """Step `normalize`: build the snapshot and its observed facts. Idempotent per (document, generation)."""
    existing = db.scalars(select(Snapshot).where(
        Snapshot.raw_document_id == doc.id, Snapshot.generation == source.generation, Snapshot.active.is_(True))).first()
    if existing:
        return existing
    passages = to_passages(doc.content, doc.content_type)
    facts, rejected = extract_facts(passages)
    snap = Snapshot(
        workspace_id=doc.workspace_id, source_id=source.id, raw_document_id=doc.id, version=doc.version,
        generation=source.generation, normalizer_version=NORMALIZER_VERSION,
        passages=[p.as_dict() for p in passages], rejected=rejected,
    )
    db.add(snap)
    db.flush()
    for f in facts:
        db.add(Fact(
            workspace_id=doc.workspace_id, source_id=source.id, snapshot_id=snap.id, generation=source.generation,
            competitor=source.competitor, plan=f.plan, region=source.region, currency=f.currency, amount=f.amount,
            billing_unit=f.billing_unit, billing_period=f.billing_period, valid_from=doc.effective_date,
            passage_index=f.passage_index,
        ))
    db.flush()
    return snap


def diff_document(db: Session, snap: Snapshot, source: Source) -> list[dict]:
    """Step `diff`: before/after passages against the previous snapshot of the same source."""
    prev = _prev_snapshot(db, source, snap.version)
    hunks = diff_passages(prev.passages, snap.passages) if prev else []
    snap.diff = hunks
    db.flush()
    return hunks


# ---------------------------------------------------------------- analyst
def current_facts(db: Session, snapshot_id: str) -> dict[str, Fact]:
    """Facts of a snapshot keyed by lower-cased plan; a human correction replaces the observed row it corrects."""
    rows = db.scalars(select(Fact).where(Fact.snapshot_id == snapshot_id, Fact.active.is_(True), Fact.status.not_in(("corrected", "reverted"))))
    return {f.plan.lower(): f for f in rows}


def monthly(f: Fact) -> Decimal:
    return f.amount / Decimal(MONTHS_PER[f.billing_period])


def _passage(snap: Snapshot | None, index: int | None) -> str | None:
    if snap is None or index is None:
        return None
    for p in snap.passages:
        if p["i"] == index:
            return p["text"]
    return None


def analyze_document(db: Session, snap: Snapshot, source: Source, doc: RawDocument) -> list[Change]:
    """Step `analyze`: separate cosmetic from substantive. A change is material only if a tracked fact changed."""
    existing = list(db.scalars(select(Change).where(Change.to_snapshot_id == snap.id, Change.active.is_(True))))
    if existing:
        return existing
    prev = _prev_snapshot(db, source, snap.version)
    if prev is None:
        return []  # baseline capture: nothing to compare with
    before, after = current_facts(db, prev.id), current_facts(db, snap.id)
    out: list[Change] = []

    def add(classification: str, kind: str, plan: str | None, reason: str, bf: Fact | None, af: Fact | None,
            bp: str | None = None, ap: str | None = None) -> None:
        key = None
        if classification == "material":
            key = sha({"c": source.competitor.lower(), "p": (plan or "").lower(), "r": source.region, "k": kind,
                       "b": [dstr(bf.amount), bf.currency, bf.billing_period] if bf else None,
                       "a": [dstr(af.amount), af.currency, af.billing_period] if af else None})
        dup = None
        if key:
            dup = db.scalars(select(Change).where(
                Change.workspace_id == source.workspace_id, Change.cluster_key == key, Change.active.is_(True),
                Change.duplicate_of_id.is_(None), Change.status == "active").order_by(Change.detected_at).limit(1)).first()
        ch = Change(
            workspace_id=source.workspace_id, source_id=source.id, from_snapshot_id=prev.id, to_snapshot_id=snap.id,
            generation=source.generation, classification=classification, kind=kind, competitor=source.competitor,
            plan=plan, region=source.region, before_fact_id=bf.id if bf else None, after_fact_id=af.id if af else None,
            before_passage=bp if bp is not None else _passage(prev, bf.passage_index if bf else None),
            after_passage=ap if ap is not None else _passage(snap, af.passage_index if af else None),
            reason=reason, cluster_key=key, duplicate_of_id=dup.id if dup else None,
            effective_date=doc.effective_date, captured_at=doc.captured_at,
        )
        db.add(ch)
        out.append(ch)

    for key in sorted(set(before) | set(after)):
        b, a = before.get(key), after.get(key)
        if b and a:
            if b.currency != a.currency:
                add("material", "currency", a.plan, f"currency changed from {b.currency} to {a.currency}", b, a)
            elif b.billing_unit != a.billing_unit:
                add("material", "billing_unit", a.plan, f"billing unit changed from {b.billing_unit} to {a.billing_unit}", b, a)
            elif b.billing_period != a.billing_period:
                add("material", "billing_period", a.plan,
                    f"billing period changed from {b.billing_period} to {a.billing_period}; compared on a per-month basis", b, a)
            elif b.amount != a.amount:
                add("material", "price", a.plan, f"price changed from {dstr(b.amount)} to {dstr(a.amount)} {a.currency} per {a.billing_unit} per {a.billing_period}", b, a)
            if a.valid_from >= b.valid_from and (b.amount, b.currency, b.billing_period, b.billing_unit) != (a.amount, a.currency, a.billing_period, a.billing_unit):
                b.valid_to = a.valid_from  # validity interval of the superseded fact closes
        elif a and not b:
            add("material", "plan_added", a.plan, f"plan '{a.plan}' appeared", None, a)
        elif b and not a:
            import re as _re

            still = next((p["text"] for p in snap.passages if p["region"] == "content"
                          and _re.search(rf"(?<![A-Za-z0-9]){_re.escape(b.plan)}(?![A-Za-z0-9])", p["text"], _re.I)), None)
            if still is not None:
                # The plan is still on the page but its price could not be read. Do not claim it was removed.
                add("material", "price_unreadable", b.plan,
                    f"plan '{b.plan}' is still listed but its price could not be read; a person needs to check and correct it", b, None, ap=still)
            else:
                b.valid_to = doc.effective_date
                add("material", "plan_removed", b.plan, f"plan '{b.plan}' no longer listed", b, None)

    hunks = snap.diff or []
    if not out and hunks:
        noise_only = all(h["region"] == "noise" for h in hunks)
        reason = ("only navigation/boilerplate passages differ" if noise_only
                  else "text changed but no tracked pricing fact changed")
        bp = " / ".join(p["text"] for h in hunks for p in h["before"])[:1000] or None
        ap = " / ".join(p["text"] for h in hunks for p in h["after"])[:1000] or None
        add("cosmetic", "text", None, reason, None, None, bp, ap)
    db.flush()
    return out


# ---------------------------------------------------------------- skeptic
def skeptic_review(db: Session, change: Change) -> dict:
    """Step `skeptic`: challenge plan scope and corroboration. Warnings never block; they are shown to the reviewer."""
    checks: list[dict] = []

    def check(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    if change.classification != "material":
        change.skeptic = {"verdict": "not_applicable", "checks": []}
        return change.skeptic
    before = db.get(Fact, change.before_fact_id) if change.before_fact_id else None
    after = db.get(Fact, change.after_fact_id) if change.after_fact_id else None
    other_changes = db.scalar(select(func.count()).select_from(Change).where(
        Change.to_snapshot_id == change.to_snapshot_id, Change.active.is_(True), Change.classification == "material",
        Change.id != change.id)) or 0
    check("plan_scope", "pass" if change.plan else "fail",
          f"applies to plan '{change.plan}' only; {other_changes} other plan(s) changed in the same capture")
    sources = set()
    if after is not None:
        for f in db.scalars(select(Fact).where(
                Fact.workspace_id == change.workspace_id, Fact.active.is_(True), Fact.status == "active",
                func.lower(Fact.competitor) == change.competitor.lower(), func.lower(Fact.plan) == (change.plan or "").lower(),
                Fact.region == change.region, Fact.currency == after.currency, Fact.billing_period == after.billing_period)):
            if f.amount == after.amount:
                src = db.get(Source, f.source_id)
                if src and src.status == "active":
                    sources.add(src.id)
    n = len(sources)
    check("corroboration", "pass" if n >= 2 else "warn",
          f"{n} active source(s) state the new value" + ("" if n >= 2 else "; single-source claim, not independently corroborated"))
    if before is not None and after is not None:
        check("unit_consistency", "pass" if before.billing_unit == after.billing_unit else "warn",
              f"billing unit {before.billing_unit} -> {after.billing_unit}")
        if before.amount == 0:
            check("zero_base", "warn", "previous price is zero; a percentage change is undefined and is not shown")
    deals = db.scalar(select(func.count()).select_from(Deal).where(
        Deal.workspace_id == change.workspace_id, func.lower(Deal.competitor) == change.competitor.lower(),
        func.lower(Deal.plan) == (change.plan or "").lower())) or 0
    check("deal_scope", "pass" if deals else "warn", f"{deals} deal(s) reference this competitor plan")
    if change.duplicate_of_id:
        check("duplicate", "warn", f"same announcement already recorded as change {change.duplicate_of_id}")
    verdict = "fail" if any(c["status"] == "fail" for c in checks) else ("warn" if any(c["status"] == "warn" for c in checks) else "pass")
    change.skeptic = {"verdict": verdict, "checks": checks}
    db.flush()
    return change.skeptic


def process_document(db: Session, doc: RawDocument) -> list[Change]:
    """All four deterministic steps for one staged capture."""
    source = db.get(Source, doc.source_id)
    assert source is not None
    snap = normalize_document(db, doc, source)
    diff_document(db, snap, source)
    changes = analyze_document(db, snap, source, doc)
    for ch in changes:
        skeptic_review(db, ch)
    doc.status = "processed"
    db.flush()
    return changes


# ---------------------------------------------------------------- reprocessing, corrections, retraction
def reprocess_source(db: Session, source: Source) -> int:
    """Rebuild all derived rows from the stored originals as a new generation. Reversible via `switch_generation`."""
    _set_active(db, source, source.generation, False)
    source.max_generation += 1
    source.generation = source.max_generation
    db.flush()
    docs = list(db.scalars(select(RawDocument).where(
        RawDocument.source_id == source.id, RawDocument.status != "duplicate").order_by(RawDocument.version)))
    for doc in docs:
        doc.status = "staged"
        process_document(db, doc)
    return source.generation


def switch_generation(db: Session, source: Source, generation: int) -> None:
    if not 1 <= generation <= source.max_generation:
        raise DomainError("unknown generation", 404)
    _set_active(db, source, source.generation, False)
    source.generation = generation
    _set_active(db, source, generation, True)
    db.flush()


def _set_active(db: Session, source: Source, generation: int, active: bool) -> None:
    for model in (Snapshot, Fact, Change):
        for row in db.scalars(select(model).where(model.source_id == source.id, model.generation == generation)):  # type: ignore[attr-defined]
            row.active = active  # type: ignore[attr-defined]
    db.flush()


def correct_fact(db: Session, fact: Fact, user_id: str, *, amount: Decimal | None, plan: str | None,
                 billing_period: str | None, currency: str | None) -> Fact:
    """Human correction: the observed row is kept (status 'corrected'); a new row carries the human value."""
    if fact.status != "active" or not fact.active:
        raise DomainError("only an active fact can be corrected", 409)
    if billing_period is not None and billing_period not in MONTHS_PER:
        raise DomainError("billing_period must be month, quarter or year")
    if amount is not None and amount < 0:
        raise DomainError("amount cannot be negative")
    new = Fact(
        workspace_id=fact.workspace_id, source_id=fact.source_id, snapshot_id=fact.snapshot_id, generation=fact.generation,
        kind="human_correction", corrected_from_id=fact.id, corrected_by=user_id, competitor=fact.competitor,
        plan=plan or fact.plan, region=fact.region, currency=(currency or fact.currency).upper(),
        amount=fact.amount if amount is None else amount, billing_unit=fact.billing_unit,
        billing_period=billing_period or fact.billing_period, valid_from=fact.valid_from, passage_index=fact.passage_index,
    )
    fact.status = "corrected"
    db.add(new)
    db.flush()
    _rebuild_changes(db, db.get(Source, fact.source_id))
    return new


def revert_correction(db: Session, fact: Fact) -> Fact:
    if fact.kind != "human_correction" or fact.status != "active" or not fact.corrected_from_id:
        raise DomainError("not an active correction", 409)
    original = db.get(Fact, fact.corrected_from_id)
    assert original is not None
    fact.status = "reverted"
    original.status = "active"
    db.flush()
    _rebuild_changes(db, db.get(Source, fact.source_id))
    return original


def _rebuild_changes(db: Session, source: Source | None) -> None:
    """Re-derive changes of the active generation from snapshots + current facts (after a correction)."""
    assert source is not None
    for ch in db.scalars(select(Change).where(Change.source_id == source.id, Change.active.is_(True))):
        ch.active = False
        ch.status = "invalidated"
    db.flush()
    snaps = list(db.scalars(select(Snapshot).where(Snapshot.source_id == source.id, Snapshot.active.is_(True)).order_by(Snapshot.version)))
    for snap in snaps:
        doc = db.get(RawDocument, snap.raw_document_id)
        assert doc is not None
        for ch in analyze_document(db, snap, source, doc):
            skeptic_review(db, ch)


def retract_source(db: Session, source: Source, reason: str) -> None:
    """Retraction: the source's facts and changes stop being evidence. Dependents are invalidated by `revalidate`."""
    if source.status == "retracted":
        raise DomainError("source already retracted", 409)
    source.status = "retracted"
    source.retracted_at = now()
    source.retract_reason = reason[:300]
    for f in db.scalars(select(Fact).where(Fact.source_id == source.id, Fact.status == "active")):
        f.status = "invalidated"
    for ch in db.scalars(select(Change).where(Change.source_id == source.id, Change.status == "active")):
        ch.status = "invalidated"
    db.flush()


def restore_source(db: Session, source: Source) -> None:
    """Undo a retraction by rebuilding from the originals (a new generation; earlier results stay invalid)."""
    if source.status != "retracted":
        raise DomainError("source is not retracted", 409)
    source.status = "active"
    source.retracted_at = None
    source.retract_reason = None
    db.flush()
    reprocess_source(db, source)
