"""Exposure, cards, approvals, proposed actions, runs, Ask, presenter view and exports."""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import select

from ..clock import iso
from ..config import get_settings
from ..db import new_session
from ..llm import provider as llm
from ..models import Approval, Briefing, Card, Change, PendingAction, Run, Source
from ..schemas import ActionIn, AdvanceIn, AskIn, AssumptionsIn, CardPatch, DecisionIn, RunIn
from ..security import EDITORS, INTERNAL, REVIEWERS, Ctx, need, owned
from ..services import ask as ask_svc
from ..services import cards as cards_svc
from ..services import exports
from ..services import exposure as exposure_svc
from ..services import runs as runs_svc
from ..services.pipeline import DomainError
from ..util import audit
from .workspace import approval_view, card_view, exposure_view, latest_card, settle

router = APIRouter(prefix="/api/w/{wid}")

# Test hook: lets a test inject a scripted provider without environment variables.
provider_override: dict = {}


def _provider():
    return provider_override.get("provider") or llm.from_settings(get_settings())


# ---------------------------------------------------------------- exposure
@router.post("/changes/{cid}/exposure/preview")
def preview_exposure(cid: str, body: AssumptionsIn, ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    """Try an assumption without saving anything."""
    c = owned(ctx, Change, cid)
    result, digest, norm = exposure_svc.calculate(ctx.db, c, exposure_svc.Assumptions(**body.model_dump()))
    return {"status": "preview", "input_hash": digest, "assumptions": norm, "kind": "calculated", **result}


@router.post("/changes/{cid}/exposure")
def compute_exposure(cid: str, body: AssumptionsIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    c = owned(ctx, Change, cid)
    exp = exposure_svc.compute(ctx.db, c, exposure_svc.Assumptions(**body.model_dump()), ctx.user.id)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "exposure.computed", f"change:{c.id}", exposure=exp.id, total=exp.result["exposure_total"])
    settle(ctx)
    return exposure_view(exp) or {}


# ---------------------------------------------------------------- cards and approvals
@router.get("/cards")
def list_cards(ctx: Ctx = Depends(need(*INTERNAL))) -> list[dict]:
    cards_svc.expire_due(ctx.db, ctx.ws.id)
    ctx.db.commit()
    rows = ctx.db.scalars(select(Card).where(Card.workspace_id == ctx.ws.id).order_by(Card.created_at.desc(), Card.id))
    return [card_view(ctx.db, c) for c in rows]  # type: ignore[misc]


@router.post("/changes/{cid}/card", status_code=201)
def draft_card(cid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    c = owned(ctx, Change, cid)
    cards_svc.revalidate(ctx.db, ctx.ws.id)
    exp = exposure_svc.latest(ctx.db, c.id)
    if exp is None:
        raise DomainError("compute exposure before drafting a card", 409)
    card = cards_svc.draft(ctx.db, c, exp, ctx.user.id)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "card.drafted", f"card:{card.id}", origin=card.origin)
    ctx.db.commit()
    return card_view(ctx.db, card) or {}


@router.patch("/cards/{card_id}")
def edit_card(card_id: str, body: CardPatch, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    card = owned(ctx, Card, card_id)
    points = [p.model_dump() for p in body.talking_points] if body.talking_points is not None else None
    cards_svc.edit(ctx.db, card, body.title, points)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "card.edited", f"card:{card.id}")
    ctx.db.commit()
    return card_view(ctx.db, card) or {}


@router.post("/cards/{card_id}/request-approval", status_code=201)
def request_approval(card_id: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    card = owned(ctx, Card, card_id)
    cards_svc.revalidate(ctx.db, ctx.ws.id)
    cards_svc.expire_due(ctx.db, ctx.ws.id)
    ap = cards_svc.request_approval(ctx.db, card, ctx.user.id)
    audit(ctx.db, ctx.ws.id, ctx.user.id, "approval.requested", f"card:{card.id}", approval=ap.id, input_hash=ap.input_hash[:12])
    ctx.db.commit()
    return approval_view(ap)


@router.get("/approvals")
def list_approvals(ctx: Ctx = Depends(need(*INTERNAL))) -> list[dict]:
    cards_svc.expire_due(ctx.db, ctx.ws.id)
    ctx.db.commit()
    rows = ctx.db.scalars(select(Approval).where(Approval.workspace_id == ctx.ws.id).order_by(Approval.created_at.desc(), Approval.id))
    return [approval_view(a) for a in rows]


@router.post("/approvals/{aid}/decide")
def decide(aid: str, body: DecisionIn, ctx: Ctx = Depends(need(*REVIEWERS))) -> dict:
    ap = owned(ctx, Approval, aid)
    try:
        cards_svc.decide(ctx.db, ap, ctx.user.id, body.decision, body.note)
    except DomainError:
        ctx.db.commit()  # keep the 'invalidated' marker that explains the refusal
        raise
    audit(ctx.db, ctx.ws.id, ctx.user.id, f"approval.{ap.status}", f"card:{ap.card_id}", approval=ap.id, input_hash=ap.input_hash[:12])
    ctx.db.commit()
    return approval_view(ap)


# ---------------------------------------------------------------- proposed actions (preview before any change)
def action_view(a: PendingAction) -> dict:
    return {"id": a.id, "action": a.action, "change_id": a.change_id, "origin": a.origin, "status": a.status, "preview": a.preview,
            "input_hash": a.input_hash, "applied_by": a.applied_by, "created_at": iso(a.created_at), "kind": "suggestion"}


@router.get("/actions")
def list_actions(ctx: Ctx = Depends(need(*INTERNAL))) -> list[dict]:
    rows = ctx.db.scalars(select(PendingAction).where(PendingAction.workspace_id == ctx.ws.id).order_by(PendingAction.created_at.desc(), PendingAction.id).limit(50))
    return [action_view(a) for a in rows]


@router.post("/changes/{cid}/actions", status_code=201)
def propose_action(cid: str, body: ActionIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    c = owned(ctx, Change, cid)
    pa = cards_svc.propose(ctx.db, c, body.action)
    ctx.db.commit()
    return action_view(pa)


@router.post("/actions/{aid}/apply")
def apply_action(aid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    pa = owned(ctx, PendingAction, aid)
    try:
        out = cards_svc.apply_action(ctx.db, pa, "human", ctx.user.id)
    except DomainError:
        ctx.db.commit()
        raise
    audit(ctx.db, ctx.ws.id, ctx.user.id, "action.applied", f"change:{pa.change_id}", step=pa.action)
    ctx.db.commit()
    return {**action_view(pa), "result": out}


@router.post("/actions/{aid}/dismiss")
def dismiss_action(aid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    pa = owned(ctx, PendingAction, aid)
    if pa.status != "pending":
        raise DomainError(f"action is '{pa.status}'", 409)
    pa.status = "dismissed"
    ctx.db.commit()
    return action_view(pa)


# ---------------------------------------------------------------- runs
@router.post("/runs", status_code=202)
def start_run(body: RunIn, response: Response, ctx: Ctx = Depends(need(*EDITORS)),
              idempotency_key: str | None = Header(default=None, max_length=100)) -> dict:
    src = owned(ctx, Source, body.source_id)
    if src.status == "retracted":
        raise DomainError("source is retracted", 409)
    params = {"source_id": src.id, "through": body.through, "trigger": "manual",
              "assumptions": body.assumptions.model_dump() if body.assumptions else None}
    run, created = runs_svc.create(ctx.db, ctx.ws, ctx.user.id, "process", params, idempotency_key, body.step_mode)
    if created:
        audit(ctx.db, ctx.ws.id, ctx.user.id, "run.started", f"run:{run.id}", through=body.through, step_mode=body.step_mode)
    ctx.db.commit()
    if not created:
        response.status_code = 200
        return runs_svc.run_view(run) | {"idempotent_replay": True}
    if body.step_mode:
        return runs_svc.run_view(run)
    if body.wait:
        runs_svc.advance(ctx.db, run)
        response.status_code = 200
    else:
        runs_svc.start_background(run.id)
    return runs_svc.run_view(run)


@router.get("/runs")
def list_runs(ctx: Ctx = Depends(need(*INTERNAL))) -> list[dict]:
    rows = ctx.db.scalars(select(Run).where(Run.workspace_id == ctx.ws.id).order_by(Run.created_at.desc(), Run.id).limit(50))
    return [runs_svc.run_view(r) for r in rows]


@router.get("/runs/{rid}")
def get_run(rid: str, ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    return runs_svc.run_view(owned(ctx, Run, rid))


@router.get("/runs/{rid}/trace")
def run_trace(rid: str, ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    return runs_svc.trace(ctx.db, owned(ctx, Run, rid))


@router.post("/runs/{rid}/advance")
def advance_run(rid: str, body: AdvanceIn, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    run = owned(ctx, Run, rid)
    if run.status not in ("paused", "interrupted", "failed"):
        raise DomainError(f"run is '{run.status}' and cannot be advanced", 409)
    runs_svc.advance(ctx.db, run, body.steps)
    return runs_svc.run_view(run)


@router.post("/runs/{rid}/resume")
def resume_run(rid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    run = owned(ctx, Run, rid)
    if run.status not in ("paused", "interrupted", "failed"):
        raise DomainError(f"run is '{run.status}' and cannot be resumed", 409)
    runs_svc.advance(ctx.db, run)
    return runs_svc.run_view(run)


@router.post("/runs/{rid}/cancel")
def cancel_run(rid: str, ctx: Ctx = Depends(need(*EDITORS))) -> dict:
    run = owned(ctx, Run, rid)
    if run.status in runs_svc.TERMINAL:
        raise DomainError(f"run already '{run.status}'", 409)
    run.cancel_requested = True
    if run.status in ("paused", "interrupted", "queued", "failed"):
        runs_svc.advance(ctx.db, run)  # nothing is executing: finalize the cancellation now
    audit(ctx.db, ctx.ws.id, ctx.user.id, "run.cancel_requested", f"run:{run.id}")
    ctx.db.commit()
    return runs_svc.run_view(run)


@router.get("/runs/{rid}/events")
def run_events(rid: str, request: Request, after: int = 0, ctx: Ctx = Depends(need(*INTERNAL)),
               last_event_id: str | None = Header(default=None)) -> StreamingResponse:
    """Server-sent events. Each event id is its sequence number; reconnect with `?after=` or Last-Event-ID."""
    run = owned(ctx, Run, rid)
    start = max(after, int(last_event_id) if last_event_id and last_event_id.isdigit() else 0)
    run_id = run.id

    def stream():
        seq, idle, db = start, 0.0, new_session()
        try:
            while True:
                db.expire_all()
                current = db.get(Run, run_id)
                events = runs_svc.events_after(db, run_id, seq)
                for e in events:
                    seq = e.seq
                    yield f"id: {e.seq}\nevent: step\ndata: {json.dumps(runs_svc.event_view(e))}\n\n"
                if current is None or (current.status not in ("running", "queued") and not events):
                    if current is not None:
                        yield f"event: status\ndata: {json.dumps(runs_svc.run_view(current))}\n\n"
                    return
                if not events:
                    idle += 0.25
                    if idle >= 15:
                        idle = 0
                        yield ": keep-alive\n\n"
                    time.sleep(0.25)
        finally:
            db.close()

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- Ask
@router.get("/ask/suggestions")
def ask_suggestions(ctx: Ctx = Depends(need(*INTERNAL)), change_id: str | None = None) -> dict:
    return {"questions": ask_svc.suggestions(ctx.db, ctx.ws, change_id)}


@router.post("/ask")
def ask(body: AskIn, ctx: Ctx = Depends(need(*INTERNAL))) -> dict:
    if body.change_id:
        owned(ctx, Change, body.change_id)
    s = get_settings()
    budget = llm.Budget(s.llm_max_tokens_per_run, s.llm_max_cost_per_run)
    out = ask_svc.ask(ctx.db, ctx.ws, ctx.user.id, body.question, body.change_id, _provider(), budget)
    ctx.db.commit()
    return {"run_id": out.run.id, "answer": out.answer, "status": out.status, "planner": out.planner, "evidence": out.evidence,
            "challenges": out.challenges, "proposed_actions": out.proposed_actions, "usage": out.usage}


# ---------------------------------------------------------------- presenter (redacted at the API boundary)
def briefing_view(b: Briefing) -> dict:
    return {"id": b.id, "title": b.content["title"], "competitor": b.content["competitor"], "plan": b.content["plan"],
            "statements": b.content["statements"], "approved_at": iso(b.approved_at), "expires_at": iso(b.expires_at)}


@router.get("/presenter/briefings")
def presenter_briefings(ctx: Ctx = Depends(need())) -> dict:
    """Any member, including the sales role. Returns approved, unexpired language and source dates only."""
    cards_svc.revalidate(ctx.db, ctx.ws.id)
    cards_svc.expire_due(ctx.db, ctx.ws.id)
    ctx.db.commit()
    rows = ctx.db.scalars(select(Briefing).where(Briefing.workspace_id == ctx.ws.id, Briefing.status == "active").order_by(Briefing.approved_at.desc(), Briefing.id))
    withdrawn = ctx.db.scalars(select(Briefing).where(Briefing.workspace_id == ctx.ws.id, Briefing.status != "active"))
    return {"briefings": [briefing_view(b) for b in rows], "withdrawn_count": len(list(withdrawn)), "workspace": ctx.ws.name}


@router.get("/presenter/briefings/{bid}/export.md", response_class=PlainTextResponse)
def presenter_export(bid: str, ctx: Ctx = Depends(need())) -> PlainTextResponse:
    b = owned(ctx, Briefing, bid)
    cards_svc.revalidate(ctx.db, ctx.ws.id)
    cards_svc.expire_due(ctx.db, ctx.ws.id)
    ctx.db.commit()
    if b.status != "active":
        raise HTTPException(410, f"this briefing was withdrawn ({b.invalid_reason or b.status})")
    return PlainTextResponse(exports.briefing_markdown(b), media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="briefing-{b.id[:8]}.md"'})


# ---------------------------------------------------------------- internal exports
@router.get("/changes/{cid}/export.json")
def export_json(cid: str, ctx: Ctx = Depends(need(*INTERNAL))) -> Response:
    c = owned(ctx, Change, cid)
    cards_svc.revalidate(ctx.db, ctx.ws.id)
    ctx.db.commit()
    bundle = exports.change_bundle(ctx.db, c, exposure_svc.latest(ctx.db, c.id), latest_card(ctx.db, c.id))
    audit(ctx.db, ctx.ws.id, ctx.user.id, "export.json", f"change:{c.id}")
    ctx.db.commit()
    return Response(json.dumps(bundle, indent=2, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="prism-decision-{c.id[:8]}.json"'})


@router.get("/changes/{cid}/export.csv", response_class=PlainTextResponse)
def export_csv(cid: str, ctx: Ctx = Depends(need(*INTERNAL))) -> PlainTextResponse:
    c = owned(ctx, Change, cid)
    cards_svc.revalidate(ctx.db, ctx.ws.id)
    ctx.db.commit()
    exp = exposure_svc.latest(ctx.db, c.id)
    if exp is None:
        raise HTTPException(409, "no exposure has been computed for this change")
    audit(ctx.db, ctx.ws.id, ctx.user.id, "export.csv", f"change:{c.id}")
    ctx.db.commit()
    return PlainTextResponse(exports.deals_csv(exp), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="prism-exposure-{c.id[:8]}.csv"'})
