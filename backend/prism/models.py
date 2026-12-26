"""Relational model (schema version 1).

Typed boundary, enforced by table:
  observed facts      -> raw_documents (originals), snapshots, facts
  calculated results  -> changes, exposures
  model suggestions   -> run_events(origin='model'), pending_actions(origin='model')
  human decisions     -> approvals, fact corrections (facts.kind='human_correction'), audit_log
Originals (raw_documents) are never mutated by transformations (snapshots/facts).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from .clock import now


def uid() -> str:
    return uuid.uuid4().hex


class Money(TypeDecorator):
    """Exact decimal stored as text: SQLite has no decimal type and floats would round."""

    impl = String(40)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else format(Decimal(value), "f")

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[str]:
    return mapped_column(String(32), primary_key=True, default=uid)


def _ws() -> Mapped[str]:
    return mapped_column(String(32), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = _pk()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10), default="fresh")  # fresh | demo
    mode: Mapped[str] = mapped_column(String(10), default="offline")  # offline | assisted | bounded
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    policy: Mapped[dict] = mapped_column(JSON, default=dict)
    appearance: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = _pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    appearance: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Membership(Base):
    __tablename__ = "memberships"
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(10))  # admin | analyst | reviewer | sales


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    competitor: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10))  # feed | snapshot | note
    url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    region: Mapped[str] = mapped_column(String(40), default="global")
    license_note: Mapped[str] = mapped_column(String(300), default="")
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | retracted
    retracted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    retract_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    fetch_interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    generation: Mapped[int] = mapped_column(Integer, default=1)  # active derived generation
    max_generation: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class RawDocument(Base):
    """Original capture, stored verbatim. Never edited after insert except `status`."""

    __tablename__ = "raw_documents"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(String(20))  # html | text
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    effective_date: Mapped[date] = mapped_column(Date)
    origin: Mapped[str] = mapped_column(String(12), default="upload")  # upload | fetch | demo
    status: Mapped[str] = mapped_column(String(12), default="staged")  # staged | processed | duplicate
    __table_args__ = (UniqueConstraint("source_id", "version"),)


class Snapshot(Base):
    """Transformation of one raw document by one normalizer version."""

    __tablename__ = "snapshots"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    raw_document_id: Mapped[str] = mapped_column(ForeignKey("raw_documents.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    generation: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    normalizer_version: Mapped[str] = mapped_column(String(10))
    passages: Mapped[list] = mapped_column(JSON)  # [{i, text, region: content|noise}]
    rejected: Mapped[list] = mapped_column(JSON, default=list)  # unparsed price mentions + reasons
    diff: Mapped[list | None] = mapped_column(JSON, nullable=True)  # hunks vs previous snapshot
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Fact(Base):
    """Normalized pricing fact. Key: (source, plan, region, valid_from). Unit: currency per billing_unit per billing_period."""

    __tablename__ = "facts"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"), index=True)
    generation: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    kind: Mapped[str] = mapped_column(String(20), default="observed")  # observed | human_correction
    corrected_from_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    corrected_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    competitor: Mapped[str] = mapped_column(String(120))
    plan: Mapped[str] = mapped_column(String(80))
    region: Mapped[str] = mapped_column(String(40))
    currency: Mapped[str] = mapped_column(String(3))
    amount: Mapped[Decimal] = mapped_column(Money)
    billing_unit: Mapped[str] = mapped_column(String(20))  # seat
    billing_period: Mapped[str] = mapped_column(String(10))  # month | quarter | year
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    passage_index: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | corrected | reverted | invalidated


class Change(Base):
    """Calculated: difference between two consecutive snapshots of one source."""

    __tablename__ = "changes"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    from_snapshot_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_snapshot_id: Mapped[str] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"))
    generation: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    classification: Mapped[str] = mapped_column(String(10))  # cosmetic | material
    kind: Mapped[str] = mapped_column(String(20))  # price | billing_period | billing_unit | currency | plan_added | plan_removed | price_unreadable | text
    competitor: Mapped[str] = mapped_column(String(120))
    plan: Mapped[str | None] = mapped_column(String(80), nullable=True)
    region: Mapped[str] = mapped_column(String(40))
    before_fact_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    after_fact_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    before_passage: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_passage: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str] = mapped_column(String(400))
    cluster_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    duplicate_of_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    skeptic: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    effective_date: Mapped[date] = mapped_column(Date)
    captured_at: Mapped[datetime] = mapped_column(DateTime)
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | invalidated


class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    filename: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="preview")  # preview | committed | reverted
    rows: Mapped[list] = mapped_column(JSON)  # [{line, action: create|update|reject|duplicate, reason, data}]
    undo: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Deal(Base):
    """CRM opportunity (synthetic in demo workspaces, imported otherwise). Amount unit: workspace-independent `currency`."""

    __tablename__ = "deals"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    external_id: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(200))
    competitor: Mapped[str] = mapped_column(String(120))
    plan: Mapped[str] = mapped_column(String(80))
    segment: Mapped[str] = mapped_column(String(80), default="")
    region: Mapped[str] = mapped_column(String(40), default="global")
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))
    stage: Mapped[str] = mapped_column(String(20), default="open")  # open | won | lost
    owner: Mapped[str] = mapped_column(String(120), default="")
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    import_batch_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)
    __table_args__ = (UniqueConstraint("workspace_id", "external_id"),)


class Exposure(Base):
    """Calculated: which open deals reference the changed plan, and their combined value. Not a loss forecast."""

    __tablename__ = "exposures"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    change_id: Mapped[str] = mapped_column(ForeignKey("changes.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    assumptions: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    input_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="valid")  # valid | invalid | superseded
    invalid_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Card(Base):
    """Battlecard draft. `origin` says who wrote the language: rule (template) or model."""

    __tablename__ = "cards"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    change_id: Mapped[str] = mapped_column(ForeignKey("changes.id", ondelete="CASCADE"), index=True)
    exposure_id: Mapped[str] = mapped_column(ForeignKey("exposures.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[dict] = mapped_column(JSON)
    origin: Mapped[str] = mapped_column(String(10), default="rule")
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | pending_review | approved | invalid | expired
    invalid_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    owner_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    review_deadline: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    input_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Briefing(Base):
    """Derived from an approved card: the only content the presenter view may read."""

    __tablename__ = "briefings"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id", ondelete="CASCADE"), index=True)
    approval_id: Mapped[str] = mapped_column(String(32))
    content: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | invalid | expired
    invalid_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    approved_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Approval(Base):
    """Human decision, bound to (input hash, action, reviewer, expiry)."""

    __tablename__ = "approvals"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(30), default="approve_card")
    input_hash: Mapped[str] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(32))
    reviewer_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | approved | rejected | invalidated | expired
    note: Mapped[str] = mapped_column(String(500), default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PendingAction(Base):
    """Proposed internal step (assisted mode). Applied only by a human or by bounded-automation policy."""

    __tablename__ = "pending_actions"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    action: Mapped[str] = mapped_column(String(30))  # compute_exposure | draft_card
    change_id: Mapped[str] = mapped_column(ForeignKey("changes.id", ondelete="CASCADE"))
    origin: Mapped[str] = mapped_column(String(14))  # rule | model
    input_hash: Mapped[str] = mapped_column(String(64))
    preview: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | applied | dismissed | invalidated
    applied_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = _pk()
    workspace_id: Mapped[str] = _ws()
    kind: Mapped[str] = mapped_column(String(12))  # process | ask
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | paused | succeeded | failed | cancelled | interrupted
    mode: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    params: Mapped[dict] = mapped_column(JSON)
    params_hash: Mapped[str] = mapped_column(String(64))
    checkpoint: Mapped[dict] = mapped_column(JSON, default=dict)  # {steps: [...], done: n}
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    step_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (UniqueConstraint("workspace_id", "idempotency_key"),)


class RunEvent(Base):
    """Trace entry: decision, tool, sanitized parameters, result, evidence, duration, cost. No hidden reasoning is stored."""

    __tablename__ = "run_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    workspace_id: Mapped[str] = _ws()
    seq: Mapped[int] = mapped_column(Integer)
    ts: Mapped[datetime] = mapped_column(DateTime, default=now)
    role: Mapped[str] = mapped_column(String(14))  # watcher | analyst | skeptic | editor | planner | verifier | system
    type: Mapped[str] = mapped_column(String(20))  # step | tool_call | decision | challenge | error | status
    origin: Mapped[str] = mapped_column(String(14))  # deterministic | model | replay | human
    tool: Mapped[str | None] = mapped_column(String(40), nullable=True)
    decision: Mapped[str] = mapped_column(String(400), default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[str | None] = mapped_column(String(20), nullable=True)  # decimal USD, or None = unknown / not applicable
    __table_args__ = (UniqueConstraint("run_id", "seq"), Index("ix_run_events_run_seq", "run_id", "seq"))


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = _ws()
    ts: Mapped[datetime] = mapped_column(DateTime, default=now)
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actor_kind: Mapped[str] = mapped_column(String(10), default="human")  # human | system
    action: Mapped[str] = mapped_column(String(60))
    subject: Mapped[str] = mapped_column(String(80))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
