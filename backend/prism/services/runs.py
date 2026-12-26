"""Durable runs: planned steps, checkpoint after every step, cancellation, resume, ordered events."""
from __future__ import annotations

import threading
import time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..clock import iso, now
from ..db import new_session
from ..models import Change, RawDocument, Run, RunEvent, Snapshot, Source, Workspace
from ..util import sanitize, sha
from . import cards as cards_svc
from . import exposure as exposure_svc
from . import pipeline
from .pipeline import DomainError

TERMINAL = ("succeeded", "cancelled")  # a failed run stays resumable
# Logical roles -> the only tools each may call.
ROLE_TOOLS = {
    "watcher": {"normalize", "diff"},
    "analyst": {"analyze", "compute_exposure", "propose_action"},
    "skeptic": {"skeptic_review"},
    "editor": {"draft_card"},
    "planner": {"get_change", "list_changes", "get_source_status", "find_deals", "compute_exposure", "get_card_status"},
    "verifier": {"verify_answer"},
    "system": set(),
}


def emit(db: Session, run: Run, role: str, type_: str, origin: str = "deterministic", *, decision: str = "", tool: str | None = None,
         params: dict | None = None, result: dict | None = None, evidence: list | None = None, duration_ms: int = 0,
         cost: str | None = None) -> RunEvent:
    if tool is not None and tool not in ROLE_TOOLS[role]:
        raise PermissionError(f"role '{role}' may not call tool '{tool}'")
    seq = (db.scalar(select(func.max(RunEvent.seq)).where(RunEvent.run_id == run.id)) or 0) + 1
    ev = RunEvent(run_id=run.id, workspace_id=run.workspace_id, seq=seq, role=role, type=type_, origin=origin, decision=decision[:400],
                  tool=tool, params=sanitize(params or {}), result=sanitize(result or {}), evidence=evidence or [],
                  duration_ms=duration_ms, cost=cost)
    db.add(ev)
    db.flush()
    return ev


def event_view(e: RunEvent) -> dict:
    return {"seq": e.seq, "ts": iso(e.ts), "role": e.role, "type": e.type, "origin": e.origin, "tool": e.tool, "decision": e.decision,
            "params": e.params, "result": e.result, "evidence": e.evidence, "duration_ms": e.duration_ms, "cost": e.cost}


def run_view(r: Run) -> dict:
    cp = r.checkpoint or {}
    steps = cp.get("steps", [])
    return {"id": r.id, "kind": r.kind, "status": r.status, "mode": r.mode, "step_mode": r.step_mode, "params": r.params,
            "steps_total": len(steps), "steps_done": cp.get("done", 0),
            "next_step": steps[cp.get("done", 0)].split(":")[0] if cp.get("done", 0) < len(steps) else None,
            "result": r.result, "error": r.error, "cancel_requested": r.cancel_requested,
            "created_at": iso(r.created_at), "finished_at": iso(r.finished_at), "run_id": r.id}


def create(db: Session, ws: Workspace, user_id: str | None, kind: str, params: dict, idempotency_key: str | None,
           step_mode: bool = False) -> tuple[Run, bool]:
    """Create a run, or return the existing one for the same idempotency key (same parameters required)."""
    digest = sha(params)
    if idempotency_key:
        existing = db.scalars(select(Run).where(Run.workspace_id == ws.id, Run.idempotency_key == idempotency_key)).first()
        if existing:
            if existing.params_hash != digest:
                raise DomainError("idempotency key was already used with different parameters", 409)
            return existing, False
    run = Run(workspace_id=ws.id, kind=kind, mode=ws.mode, idempotency_key=idempotency_key, params=params, params_hash=digest,
              step_mode=step_mode, created_by=user_id, status="paused" if step_mode else "queued")
    db.add(run)
    try:
        db.flush()
    except IntegrityError:  # concurrent request with the same key won the race
        db.rollback()
        existing = db.scalars(select(Run).where(Run.workspace_id == ws.id, Run.idempotency_key == idempotency_key)).first()
        if existing is None:
            raise
        return existing, False
    if kind == "process":
        source = db.get(Source, params["source_id"])
        assert source is not None
        steps: list[str] = []
        for doc in pipeline.staged_documents(db, source):
            steps += [f"normalize:{doc.id}", f"diff:{doc.id}", f"analyze:{doc.id}", f"skeptic:{doc.id}"]
        if params.get("through") in ("exposure", "card"):
            steps.append("exposure")
        if params.get("through") == "card":
            steps.append("card")
        run.checkpoint = {"steps": steps, "done": 0}
        emit(db, run, "system", "status", decision=f"planned {len(steps)} step(s) for {len(steps) // 4 if steps else 0} staged capture(s)",
             result={"steps": [s.split(':')[0] for s in steps]})
    db.flush()
    return run, True


def _snap(db: Session, doc: RawDocument, source: Source) -> Snapshot:
    return pipeline.normalize_document(db, doc, source)


def _targets(db: Session, source: Source) -> list[Change]:
    return list(db.scalars(select(Change).where(
        Change.source_id == source.id, Change.active.is_(True), Change.status == "active",
        Change.classification == "material", Change.duplicate_of_id.is_(None)).order_by(Change.detected_at, Change.id)))


def _execute(db: Session, run: Run, step: str) -> None:
    name, _, arg = step.partition(":")
    source = db.get(Source, run.params["source_id"])
    assert source is not None
    if source.status == "retracted":
        raise DomainError("source was retracted while the run was in progress", 409)
    t0 = time.monotonic()

    def ms() -> int:
        return int((time.monotonic() - t0) * 1000)

    if name in ("normalize", "diff", "analyze", "skeptic"):
        doc = db.get(RawDocument, arg)
        if doc is None:
            raise DomainError("capture no longer exists", 409)
        snap = _snap(db, doc, source)
        ref = [{"type": "snapshot", "id": snap.id, "version": snap.version}]
        if name == "normalize":
            emit(db, run, "watcher", "step", tool="normalize", decision=f"capture v{doc.version}: {len(snap.passages)} passages, "
                 f"{sum(1 for p in snap.passages if p['region'] == 'noise')} tagged as navigation noise",
                 params={"document_id": doc.id, "version": doc.version, "sha256": doc.sha256[:12]},
                 result={"passages": len(snap.passages), "rejected_mentions": len(snap.rejected)}, evidence=ref, duration_ms=ms())
        elif name == "diff":
            hunks = pipeline.diff_document(db, snap, source)
            emit(db, run, "watcher", "step", tool="diff", decision=f"capture v{doc.version}: {len(hunks)} changed region(s) against the previous capture",
                 params={"document_id": doc.id}, result={"hunks": len(hunks), "content_hunks": sum(1 for h in hunks if h["region"] == "content"),
                                                         "noise_hunks": sum(1 for h in hunks if h["region"] == "noise")}, evidence=ref, duration_ms=ms())
        elif name == "analyze":
            changes = pipeline.analyze_document(db, snap, source, doc)
            if not changes:
                emit(db, run, "analyst", "decision", tool="analyze", decision=f"capture v{doc.version}: no change to report (baseline or identical facts and text)",
                     params={"document_id": doc.id}, evidence=ref, duration_ms=ms())
            for ch in changes:
                emit(db, run, "analyst", "decision", tool="analyze", decision=f"{ch.classification}: {ch.reason}", params={"document_id": doc.id},
                     result={"classification": ch.classification, "kind": ch.kind, "plan": ch.plan},
                     evidence=ref + [{"type": "change", "id": ch.id}], duration_ms=ms())
        else:
            changes = list(db.scalars(select(Change).where(Change.to_snapshot_id == snap.id, Change.active.is_(True))))
            for ch in changes:
                verdict = pipeline.skeptic_review(db, ch)
                if ch.classification == "material":
                    emit(db, run, "skeptic", "decision", tool="skeptic_review", decision=f"verdict {verdict['verdict']} on {ch.kind} change for plan '{ch.plan}'",
                         params={"change_id": ch.id}, result=verdict, evidence=[{"type": "change", "id": ch.id}], duration_ms=ms())
            doc.status = "processed"
    elif name == "exposure":
        ws = db.get(Workspace, run.workspace_id)
        assert ws is not None
        propose_only = run.params.get("trigger") == "schedule" and ws.mode == "assisted"
        for ch in _targets(db, source):
            if propose_only:
                pa = cards_svc.propose(db, ch, "draft_card" if run.params.get("through") == "card" else "compute_exposure")
                emit(db, run, "analyst", "step", tool="propose_action", decision="assisted mode: proposed for human preview, not applied",
                     params={"change_id": ch.id, "action": pa.action}, result=pa.preview, evidence=[{"type": "pending_action", "id": pa.id}], duration_ms=ms())
                continue
            prior = exposure_svc.latest(db, ch.id)
            exp = exposure_svc.compute(db, ch, exposure_svc.Assumptions(**(run.params.get("assumptions") or (prior.assumptions if prior else {}))),
                                       run.created_by, run.id)
            emit(db, run, "analyst", "step", tool="compute_exposure",
                 decision=f"{exp.result['applicable_count']} applicable deal(s); exposure {exp.result['currency']} {exp.result['exposure_total']} (not a loss forecast)",
                 params={"change_id": ch.id, "assumptions": exp.assumptions},
                 result={"exposure_total": exp.result["exposure_total"], "applicable_count": exp.result["applicable_count"], "growth_pct": exp.result["growth"]["pct"]},
                 evidence=[{"type": "change", "id": ch.id}, {"type": "exposure", "id": exp.id}], duration_ms=ms())
    elif name == "card":
        for ch in _targets(db, source):
            latest = exposure_svc.latest(db, ch.id)
            if latest is None or latest.status != "valid":
                continue
            try:
                card = cards_svc.draft(db, ch, latest, run.created_by)
            except DomainError as exc:
                emit(db, run, "editor", "decision", tool="draft_card", decision=f"no draft: {exc.message}", params={"change_id": ch.id},
                     evidence=[{"type": "change", "id": ch.id}], duration_ms=ms())
                continue
            emit(db, run, "editor", "step", tool="draft_card", decision=f"drafted '{card.title}' - expires {iso(card.expires_at)}; needs human review",
                 params={"change_id": ch.id}, result={"status": card.status, "talking_points": len(card.body["talking_points"])},
                 evidence=[{"type": "card", "id": card.id}], duration_ms=ms())
    else:
        raise DomainError(f"unknown step '{name}'")


def advance(db: Session, run: Run, max_steps: int | None = None) -> Run:
    """Execute pending steps. Each step and its checkpoint commit together, so a crash never half-applies a step."""
    if run.status in TERMINAL:
        return run
    steps = run.checkpoint.get("steps", [])
    executed = 0
    run.status = "running"
    db.commit()
    while run.checkpoint.get("done", 0) < len(steps):
        db.refresh(run)
        if run.cancel_requested:
            run.status, run.finished_at = "cancelled", now()
            emit(db, run, "system", "status", decision="cancelled by user; completed steps are kept")
            db.commit()
            return run
        if max_steps is not None and executed >= max_steps:
            run.status = "paused"
            db.commit()
            return run
        done = run.checkpoint["done"]
        try:
            _execute(db, run, steps[done])
            run.checkpoint = {"steps": steps, "done": done + 1}
            db.commit()
        except Exception as exc:  # noqa: BLE001 - the run records the failure and stays resumable
            db.rollback()
            db.refresh(run)
            message = exc.message if isinstance(exc, DomainError) else f"{type(exc).__name__}: internal error"
            run.status, run.error = "failed", message[:500]
            emit(db, run, "system", "error", decision=f"step '{steps[done].split(':')[0]}' failed: {message}")
            db.commit()
            return run
        executed += 1
    _finish(db, run)
    return run


def _finish(db: Session, run: Run) -> None:
    source = db.get(Source, run.params["source_id"])
    assert source is not None
    counts = cards_svc.revalidate(db, run.workspace_id)
    changes = list(db.scalars(select(Change).where(Change.source_id == source.id, Change.active.is_(True))))
    run.result = {"material_changes": sum(1 for c in changes if c.classification == "material" and c.status == "active"),
                  "cosmetic_changes": sum(1 for c in changes if c.classification == "cosmetic"), "revalidated": counts}
    run.status, run.finished_at, run.error = "succeeded", now(), None
    emit(db, run, "system", "status", decision="run complete", result=run.result)
    db.commit()


def start_background(run_id: str) -> threading.Thread:
    def work() -> None:
        db = new_session()
        try:
            run = db.get(Run, run_id)
            if run is not None:
                advance(db, run)
        finally:
            db.close()

    t = threading.Thread(target=work, name=f"run-{run_id[:8]}", daemon=True)
    t.start()
    return t


def recover_interrupted(db: Session) -> int:
    """At startup: runs left 'running' or 'queued' by a dead process become 'interrupted' and can be resumed."""
    n = 0
    for run in db.scalars(select(Run).where(Run.status.in_(("running", "queued")))):
        run.status = "interrupted"
        emit(db, run, "system", "status", decision="process restarted while the run was active; resume continues from the last checkpoint")
        n += 1
    db.commit()
    return n


def events_after(db: Session, run_id: str, after: int) -> list[RunEvent]:
    return list(db.scalars(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.seq > after).order_by(RunEvent.seq)))


def trace(db: Session, run: Run) -> dict[str, Any]:
    return {"run": run_view(run), "events": [event_view(e) for e in events_after(db, run.id, 0)]}
