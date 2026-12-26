"""Workspace-scoped routes: sources, captures, changes, deals, imports, settings. Every route uses `need(...)`."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from ..clock import iso
from ..config import get_settings
from ..llm import provider as llm
from ..models import (
    Approval,
    AuditLog,
    Briefing,
    Card,
    Change,
    Deal,
    Exposure,
    Fact,
    ImportBatch,
    Membership,
    PendingAction,
    RawDocument,
    Run,
    Snapshot,
    Source,
    User,
)
from ..schemas import (
    Appearance,
    DealPatch,
    DemoCaptureIn,
    DocumentIn,
    FactCorrectionIn,
    GenerationIn,
    ImportIn,
    MemberIn,
    RetractIn,
    SettingsIn,
    SourceIn,
)
from ..security import EDITORS, INTERNAL, Ctx, need, owned
from ..services import cards as cards_svc
from ..services import demo, fetcher, imports, pipeline
from ..services import exposure as exposure_svc
from ..services.normalize import MONTHS_PER
from ..services.pipeline import DomainError
from ..util import audit, dstr

router = APIRouter(prefix="/api/w/{wid}")


def settle(ctx: Ctx) -> dict:
    """After any change to evidence or deals: recheck derived records, let bounded automation follow up, commit."""
    counts = cards_svc.revalidate(ctx.db, ctx.ws.id)
    if ctx.ws.mode == "bounded":
        allow = set(cards_svc.policy(ctx.ws)["automation_allowlist"]) & cards_svc.AUTOMATABLE
        for ch in ctx.db.scalars(select(Change).where(Change.workspace_id == ctx.ws.id, Change.active.is_(True), Change.status == "active",
                                                      Change.classification == "material", Change.duplicate_of_id.is_(None))):
            exp = exposure_svc.latest(ctx.db, ch.id)
            if exp is not None and exp.status == "invalid" and allow:
                src = ctx.db.get(Source, ch.source_id)
                if src is not None and src.status == "active":
                    pa = cards_svc.propose(ctx.db, ch, "draft_card" if "draft_card" in allow else "compute_exposure")
                    cards_svc.apply_action(ctx.db, pa, "bounded-automation", None)
                    audit(ctx.db, ctx.ws.id, None, "automation.applied", f"change:{ch.id}", step=pa.action)
    ctx.db.commit()
    return counts


def source_view(s: Source, staged: int = 0) -> dict:
    return {"id": s.id, "competitor": s.competitor, "name": s.name, "kind": s.kind, "url": s.url, "region": s.region,
            "license_note": s.license_note, "status": s.status, "retracted_at": iso(s.retracted_at), "retract_reason": s.retract_reason,
            "fetch_interval_minutes": s.fetch_interval_minutes, "last_fetched_at": iso(s.last_fetched_at), "generation": s.generation,
            "max_generation": s.max_generation, "owner_id": s.owner_id, "staged": staged}


def fact_view(f: Fact) -> dict:
    return {"id": f.id, "plan": f.plan, "region": f.region, "currency": f.currency, "amount": dstr(f.amount), "billing_unit": f.billing_unit,
            "billing_period": f.billing_period, "monthly_amount": dstr(pipeline.monthly(f)), "valid_from": str(f.valid_from),
            "valid_to": str(f.valid_to) if f.valid_to else None, "status": f.status, "kind": f.kind, "snapshot_id": f.snapshot_id,
            "passage_index": f.passage_index, "corrected_from_id": f.corrected_from_id}


def deal_view(d: Deal) -> dict:
    return {"id": d.id, "external_id": d.external_id, "name": d.name, "competitor": d.competitor, "plan": d.plan, "segment": d.segment,
            "region": d.region, "amount": dstr(d.amount), "currency": d.currency, "stage": d.stage, "owner": d.owner, "synthetic": d.synthetic}


def change_view(db, c: Change, src: Source | None = None) -> dict:
    src = src or db.get(Source, c.source_id)
    valid = bool(c.active and c.status == "active" and src and src.status == "active")
    return {"id": c.id, "source_id": c.source_id, "source_name": src.name if src else "", "classification": c.classification, "kind": c.kind,
            "competitor": c.competitor, "plan": c.plan, "region": c.region, "reason": c.reason, "status": c.status, "valid": valid,
            "duplicate_of_id": c.duplicate_of_id, "effective_date": str(c.effective_date), "captured_at": iso(c.captured_at),
            "detected_at": iso(c.detected_at), "skeptic": c.skeptic, "before_passage": c.before_passage, "after_passage": c.after_passage,
            "invalid_reason": None if valid else ("source retracted" if src and src.status == "retracted" else "superseded")}


def exposure_view(e: Exposure | None) -> dict | None:
    if e is None:
        return None
    return {"id": e.id, "status": e.status, "invalid_reason": e.invalid_reason, "input_hash": e.input_hash, "assumptions": e.assumptions,
            "created_at": iso(e.created_at), "kind": "calculated", **e.result}


def card_view(db, c: Card | None) -> dict | None:
    if c is None:
        return None
    aps = list(db.scalars(select(Approval).where(Approval.card_id == c.id).order_by(Approval.created_at.desc(), Approval.id)))
    return {"id": c.id, "change_id": c.change_id, "exposure_id": c.exposure_id, "title": c.title, "status": c.status, "origin": c.origin,
            "invalid_reason": c.invalid_reason, "owner_id": c.owner_id, "review_deadline": iso(c.review_deadline), "expires_at": iso(c.expires_at),
            "input_hash": c.input_hash, "talking_points": c.body["talking_points"], "internal_notes": c.body["internal_notes"],
            "created_at": iso(c.created_at), "updated_at": iso(c.updated_at),
            "approvals": [approval_view(a) for a in aps]}


def approval_view(a: Approval) -> dict:
    return {"id": a.id, "card_id": a.card_id, "action": a.action, "status": a.status, "input_hash": a.input_hash, "requested_by": a.requested_by,
            "reviewer_id": a.reviewer_id, "note": a.note, "expires_at": iso(a.expires_at), "created_at": iso(a.created_at),
            "decided_at": iso(a.decided_at), "kind": "human_decision"}


def latest_card(db, change_id: str) -> Card | None:
    return db.scalars(select(Card).where(Card.change_id == change_id).order_by(Card.created_at.desc(), Card.id).limit(1)).first()


# ---------------------------------------------------------------- overview, settings, members
@router.get("/overview")
def overview(ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    db, ws = ctx.db, ctx.ws
    cards_svc.expire_due(db, ws.id)
    db.commit()
    count = lambda model, *where: db.scalar(select(func.count()).select_from(model).where(model.workspace_id == ws.id, *where)) or 0  # noqa: E731
    staged = db.execute(select(RawDocument.source_id, func.count()).where(RawDocument.workspace_id == ws.id, RawDocument.status == "staged")
                        .group_by(RawDocument.source_id)).all()
    return {
        "workspace": {"id": ws.id, "name": ws.name, "kind": ws.kind, "mode": ws.mode, "currency": ws.currency, "policy": cards_svc.policy(ws),
                      "appearance": ws.appearance},
        "role": ctx.role,
        "counts": {"sources": count(Source), "deals": count(Deal), "changes": count(Change, Change.active.is_(True)),
                   "material": count(Change, Change.active.is_(True), Change.classification == "material", Change.status == "active"),
                   "cards_pending": count(Card, Card.status == "pending_review"), "cards_approved": count(Card, Card.status == "approved"),
                   "cards_invalid": count(Card, Card.status.in_(("invalid", "expired"))),
                   "pending_actions": count(PendingAction, PendingAction.status == "pending"),
                   "runs_active": count(Run, Run.status.in_(("running", "queued", "paused", "interrupted")))},
        "staged": [{"source_id": sid, "count": n} for sid, n in staged],
        "llm": llm.status(get_settings()),
    }


@router.patch("/settings")
def update_settings(body: SettingsIn, ctx: Ctx = Depends(need("admin"))) -> dict:
    ws = ctx.ws
    if body.name:
        ws.name = body.name
    if body.policy:
        ws.policy = {**(ws.policy or {}), **body.policy.model_dump(exclude_none=True)}
    recheck = None
    if body.mode and body.mode != ws.mode:
        before = ws.mode
        ws.mode = body.mode
        recheck = cards_svc.recheck_mode(ctx.db, ws)  # validated work is kept; pending actions are rechecked
        audit(ctx.db, ws.id, ctx.user.id, "mode.changed", f"workspace:{ws.id}", before=before, after=body.mode, recheck=recheck)
    else:
        audit(ctx.db, ws.id, ctx.user.id, "settings.changed", f"workspace:{ws.id}", fields=sorted(body.model_dump(exclude_none=True)))
    ctx.db.commit()
    return {"mode": ws.mode, "policy": cards_svc.policy(ws), "name": ws.name, "recheck": recheck}


@router.put("/appearance")
def set_workspace_appearance(body: Appearance | None = None, ctx: Ctx = Depends(need("admin"))) -> dict:
    ctx.ws.appearance = body.model_dump() if body else None
    ctx.db.commit()
    return {"appearance": ctx.ws.appearance}


@router.get("/members")
def members(ctx: Ctx = Depends(need("admin"))) -> list[dict]:
    rows = ctx.db.execute(select(User, Membership.role).join(Membership, Membership.user_id == User.id).where(Membership.workspace_id == ctx.ws.id)).all()
    return [{"user_id": u.id, "email": u.email, "display_name": u.display_name, "role": r} for u, r in rows]


@router.post("/members", status_code=201)
def add_member(body: MemberIn, ctx: Ctx = Depends(need("admin"))) -> dict:
    user = ctx.db.scalars(select(User).where(User.email == body.email.lower())).first()
    if user is None:
        raise HTTPException(404, "no account with that email; ask them to register first")
    m = ctx.db.get(Membership, (ctx.ws.id, user.id))
    if m:
        m.role = body.role
    else:
        ctx.db.add(Membership(workspace_id=ctx.ws.id, user_id=user.id, role=body.role))
    audit(ctx.db, ctx.ws.id, ctx.user.id, "member.set", f"user:{user.id}", role=body.role)
    ctx.db.commit()
    return {"user_id": user.id, "role": body.role}


# ---------------------------------------------------------------- sources and captures
@router.get("/sources")
def list_sources(ctx: Ctx = Depends(need(*INTERNAL))) -> list[dict]:
    staged = dict(ctx.db.execute(select(RawDocument.source_id, func.count()).where(
        RawDocument.workspace_id == ctx.ws.id, RawDocument.status == "staged").group_by(RawDocument.source_id)).all())
    return [source_view(s, staged.get(s.id, 0)) for s in ctx.db.scalars(select(Source).where(Source.workspace_id == ctx.ws.id).order_by(Source.created_at))]


@router.post("/sources", status_code=201)
def create_source(body: SourceIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    s = Source(workspace_id=ctx.ws.id, owner_id=ctx.user.id, **body.model_dump())
    ctx.db.add(s)
    ctx.db.flush()
    audit(ctx.db, ctx.ws.id, ctx.user.id, "source.created", f"source:{s.id}", name=s.name)
    ctx.db.commit()
    return source_view(s)


@router.get("/sources/{sid}")
def get_source(sid: str, ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    s = owned(ctx, Source, sid)
    docs = list(ctx.db.scalars(select(RawDocument).where(RawDocument.source_id == s.id).order_by(RawDocument.version)))
    snaps = {sn.raw_document_id: sn for sn in ctx.db.scalars(select(Snapshot).where(Snapshot.source_id == s.id, Snapshot.active.is_(True)))}
    facts = list(ctx.db.scalars(select(Fact).where(Fact.source_id == s.id, Fact.active.is_(True)).order_by(Fact.valid_from, Fact.plan)))
    return {**source_view(s, sum(1 for d in docs if d.status == "staged")),
            "documents": [{"id": d.id, "version": d.version, "sha256": d.sha256, "content_type": d.content_type, "captured_at": iso(d.captured_at),
                           "effective_date": str(d.effective_date), "origin": d.origin, "status": d.status, "bytes": len(d.content.encode()),
                           "snapshot_id": snaps[d.id].id if d.id in snaps else None,
                           "rejected": snaps[d.id].rejected if d.id in snaps else [],
                           "passages": len(snaps[d.id].passages) if d.id in snaps else None} for d in docs],
            "facts": [fact_view(f) for f in facts]}


def _check_size(content: str) -> None:
    limit = get_settings().max_upload_bytes
    if len(content.encode("utf-8", errors="replace")) > limit:
        raise HTTPException(413, f"document is larger than the {limit} byte limit")


@router.post("/sources/{sid}/documents/preview")
def preview_document(sid: str, body: DocumentIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    owned(ctx, Source, sid)
    _check_size(body.content)
    return pipeline.preview_document(body.content, body.content_type)


@router.post("/sources/{sid}/documents", status_code=201)
def add_document(sid: str, body: DocumentIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    s = owned(ctx, Source, sid)
    _check_size(body.content)
    doc = pipeline.stage_document(ctx.db, s, body.content, body.content_type, body.effective_date)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "capture.staged", f"document:{doc.id}", version=doc.version, status=doc.status)
    ctx.db.commit()
    return {"id": doc.id, "version": doc.version, "status": doc.status, "sha256": doc.sha256,
            "note": "identical to the previous capture; stored but not processed" if doc.status == "duplicate" else None}


@router.post("/sources/{sid}/fetch", status_code=201)
def fetch_now(sid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    s = owned(ctx, Source, sid)
    doc = fetcher.fetch_source(ctx.db, ctx.ws, s)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "capture.fetched", f"document:{doc.id}", url=s.url)
    ctx.db.commit()
    return {"id": doc.id, "version": doc.version, "status": doc.status}


@router.post("/sources/{sid}/retract")
def retract(sid: str, body: RetractIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    s = owned(ctx, Source, sid)
    pipeline.retract_source(ctx.db, s, body.reason)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "source.retracted", f"source:{s.id}", reason=body.reason)
    return {"source": source_view(s), "invalidated": settle(ctx)}


@router.post("/sources/{sid}/restore")
def restore(sid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    s = owned(ctx, Source, sid)
    pipeline.restore_source(ctx.db, s)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "source.restored", f"source:{s.id}", generation=s.generation)
    return {"source": source_view(s), "invalidated": settle(ctx)}


@router.post("/sources/{sid}/reprocess")
def reprocess(sid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    s = owned(ctx, Source, sid)
    if s.status == "retracted":
        raise DomainError("source is retracted; restore it instead", 409)
    gen = pipeline.reprocess_source(ctx.db, s)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "source.reprocessed", f"source:{s.id}", generation=gen)
    return {"source": source_view(s), "invalidated": settle(ctx)}


@router.post("/sources/{sid}/generation")
def set_generation(sid: str, body: GenerationIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    """Revert (or redo) a reprocessing by switching the active derived generation."""
    s = owned(ctx, Source, sid)
    pipeline.switch_generation(ctx.db, s, body.generation)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "source.generation", f"source:{s.id}", generation=body.generation)
    return {"source": source_view(s), "invalidated": settle(ctx)}


@router.post("/facts/{fid}/correct")
def correct_fact(fid: str, body: FactCorrectionIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    f = owned(ctx, Fact, fid)
    if not body.model_dump(exclude_none=True):
        raise DomainError("nothing to correct")
    new = pipeline.correct_fact(ctx.db, f, ctx.user.id, **body.model_dump())
    audit(ctx.db, ctx.ws.id, ctx.user.id, "fact.corrected", f"fact:{f.id}", new_fact=new.id, **{k: str(v) for k, v in body.model_dump(exclude_none=True).items()})
    return {"fact": fact_view(new), "invalidated": settle(ctx)}


@router.post("/facts/{fid}/revert")
def revert_fact(fid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    f = owned(ctx, Fact, fid)
    original = pipeline.revert_correction(ctx.db, f)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "fact.correction_reverted", f"fact:{f.id}")
    return {"fact": fact_view(original), "invalidated": settle(ctx)}


# ---------------------------------------------------------------- changes
@router.get("/changes")
def list_changes(ctx: Ctx = Depends(need(*INTERNAL)), classification: str | None = None) -> list[dict]:
    q = select(Change).where(Change.workspace_id == ctx.ws.id, Change.active.is_(True))
    if classification in ("material", "cosmetic"):
        q = q.where(Change.classification == classification)
    sources = {s.id: s for s in ctx.db.scalars(select(Source).where(Source.workspace_id == ctx.ws.id))}
    out = []
    for c in ctx.db.scalars(q.order_by(Change.effective_date.desc(), Change.detected_at.desc(), Change.id)):
        v = change_view(ctx.db, c, sources.get(c.source_id))
        exp = exposure_svc.latest(ctx.db, c.id)
        card = latest_card(ctx.db, c.id)
        v["exposure"] = None if exp is None else {"status": exp.status, "exposure_total": exp.result["exposure_total"], "currency": exp.result["currency"],
                                                  "applicable_count": exp.result["applicable_count"], "growth_pct": exp.result["growth"]["pct"]}
        v["card_status"] = card.status if card else None
        out.append(v)
    return out


@router.get("/changes/{cid}")
def get_change(cid: str, ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    db = ctx.db
    c = owned(ctx, Change, cid)
    cards_svc.expire_due(db, ctx.ws.id)
    db.commit()
    src = db.get(Source, c.source_id)
    snap = db.get(Snapshot, c.to_snapshot_id)
    prev = db.get(Snapshot, c.from_snapshot_id) if c.from_snapshot_id else None
    before = db.get(Fact, c.before_fact_id) if c.before_fact_id else None
    after = db.get(Fact, c.after_fact_id) if c.after_fact_id else None
    history = []
    if c.plan:
        rows = db.execute(select(Fact, Snapshot.version).join(Snapshot, Snapshot.id == Fact.snapshot_id).where(
            Fact.source_id == c.source_id, Fact.active.is_(True), Fact.status.not_in(("corrected", "reverted")), func.lower(Fact.plan) == c.plan.lower()
        ).order_by(Snapshot.version)).all()
        labels = {ch.to_snapshot_id: ch for ch in db.scalars(select(Change).where(Change.source_id == c.source_id, Change.active.is_(True)))}
        for i, (f, version) in enumerate(rows):
            ch = labels.get(f.snapshot_id)
            label = "Baseline" if i == 0 else ("Text edit" if ch is not None and ch.classification == "cosmetic" else ("Plan update" if ch is not None and ch.plan and ch.plan.lower() == c.plan.lower() else "No change"))
            history.append({"version": version, "label": label, "amount": dstr(f.amount), "monthly_amount": dstr(f.amount / MONTHS_PER[f.billing_period]),
                            "currency": f.currency, "billing_period": f.billing_period, "effective_date": str(f.valid_from), "status": f.status,
                            "fact_id": f.id, "is_selected": f.id in (c.before_fact_id, c.after_fact_id)})
    exp = exposure_svc.latest(db, c.id)
    return {**change_view(db, c, src), "source": source_view(src) if src else None,
            "before_fact": fact_view(before) if before else None, "after_fact": fact_view(after) if after else None,
            "diff": snap.diff if snap else [], "from_version": prev.version if prev else None, "to_version": snap.version if snap else None,
            "price_history": history, "exposure": exposure_view(exp), "card": card_view(db, latest_card(db, c.id))}


# ---------------------------------------------------------------- deals and imports
@router.get("/deals")
def list_deals(ctx: Ctx = Depends(need(*INTERNAL))) -> list[dict]:
    return [deal_view(d) for d in ctx.db.scalars(select(Deal).where(Deal.workspace_id == ctx.ws.id).order_by(Deal.external_id))]


@router.patch("/deals/{did}")
def patch_deal(did: str, body: DealPatch, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    d = owned(ctx, Deal, did)
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise DomainError("nothing to change")
    for k, v in changes.items():
        setattr(d, k, v)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "deal.edited", f"deal:{d.external_id}", fields=sorted(changes))
    return {"deal": deal_view(d), "invalidated": settle(ctx)}


@router.post("/imports/deals/preview", status_code=201)
def import_preview(body: ImportIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    _check_size(body.content)
    batch = imports.preview(ctx.db, ctx.ws, ctx.user.id, body.filename, body.content)
    ctx.db.commit()
    return imports.summary(batch)


@router.get("/imports")
def list_imports(ctx: Ctx = Depends(need(*INTERNAL))) -> list[dict]:
    rows = ctx.db.scalars(select(ImportBatch).where(ImportBatch.workspace_id == ctx.ws.id).order_by(ImportBatch.created_at.desc()).limit(20))
    return [{k: v for k, v in imports.summary(b).items() if k != "rows"} | {"created_at": iso(b.created_at)} for b in rows]


@router.post("/imports/{bid}/commit")
def import_commit(bid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    batch = owned(ctx, ImportBatch, bid)
    counts = imports.commit(ctx.db, batch)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "import.committed", f"import:{batch.id}", **counts)
    return {"result": counts, "invalidated": settle(ctx), **{k: v for k, v in imports.summary(batch).items() if k != "rows"}}


@router.post("/imports/{bid}/revert")
def import_revert(bid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    batch = owned(ctx, ImportBatch, bid)
    counts = imports.revert(ctx.db, batch)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "import.reverted", f"import:{batch.id}", **counts)
    return {"result": counts, "invalidated": settle(ctx), "status": batch.status}


# ---------------------------------------------------------------- history, metrics, demo
@router.get("/history")
def history(ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    names = {u.id: u.display_name for u in ctx.db.scalars(select(User).join(Membership, Membership.user_id == User.id).where(Membership.workspace_id == ctx.ws.id))}
    logs = ctx.db.scalars(select(AuditLog).where(AuditLog.workspace_id == ctx.ws.id).order_by(AuditLog.id.desc()).limit(200))
    aps = ctx.db.scalars(select(Approval).where(Approval.workspace_id == ctx.ws.id).order_by(Approval.created_at.desc(), Approval.id).limit(100))
    return {"audit": [{"id": a.id, "ts": iso(a.ts), "actor": names.get(a.actor_id or "", "system" if a.actor_kind == "system" else "former member"),
                       "actor_kind": a.actor_kind, "action": a.action, "subject": a.subject, "detail": a.detail} for a in logs],
            "approvals": [approval_view(a) | {"requested_by_name": names.get(a.requested_by, ""), "reviewer_name": names.get(a.reviewer_id or "", "")} for a in aps]}


@router.get("/metrics")
def metrics(ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    """Operational figures computed from this workspace's stored records (not a benchmark; see docs/benchmark.md)."""
    db, ws = ctx.db, ctx.ws
    changes = list(db.scalars(select(Change).where(Change.workspace_id == ws.id, Change.active.is_(True))))
    material = [c for c in changes if c.classification == "material"]
    delays = sorted((c.detected_at - c.captured_at).total_seconds() for c in material)
    stale = db.scalar(select(func.count()).select_from(Briefing).where(Briefing.workspace_id == ws.id, Briefing.status != "active")) or 0
    live = db.scalar(select(func.count()).select_from(Briefing).where(Briefing.workspace_id == ws.id, Briefing.status == "active")) or 0
    return {"captures_with_any_difference": len({c.to_snapshot_id for c in changes}), "material_changes": len(material),
            "cosmetic_changes_suppressed": len(changes) - len(material),
            "alert_delay_seconds_median": delays[len(delays) // 2] if delays else None,
            "alert_delay_note": "time from capture to detection; captures uploaded with a past capture date make this large",
            "briefings_withdrawn": stale, "briefings_live": live,
            "provenance": "computed on request from stored changes and briefings in this workspace"}


@router.post("/demo/reset")
def demo_reset(ctx: Ctx = Depends(need("admin"))) -> dict:
    if ctx.ws.kind != "demo":
        raise HTTPException(403, "only demo workspaces can be reset")
    src = demo.reset(ctx.db, ctx.ws, ctx.user.id)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "demo.reset", f"workspace:{ctx.ws.id}")
    ctx.db.commit()
    return {"source_id": src.id}


@router.post("/demo/capture", status_code=201)
def demo_capture(body: DemoCaptureIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    """Editable alternative input for the demo: stage a synthetic pricing page with a price of your choice."""
    if ctx.ws.kind != "demo":
        raise HTTPException(403, "only available in demo workspaces")
    src = ctx.db.scalars(select(Source).where(Source.workspace_id == ctx.ws.id).order_by(Source.created_at).limit(1)).first()
    if src is None:
        raise HTTPException(409, "demo source missing; reset the demo")
    page = demo.pricing_page(body.footer.replace("<", "").replace(">", ""), dstr(body.team_price) or "0")
    if body.billing_period == "year":
        page = page.replace(f"${dstr(body.team_price)} per seat / month</td></tr></table>", f"${dstr(body.team_price)} per seat / year</td></tr></table>")
    doc = pipeline.stage_document(ctx.db, src, page, "html", None, origin="demo")
    ctx.db.commit()
    return {"id": doc.id, "version": doc.version, "status": doc.status, "source_id": src.id}
