"""Authentication and workspace/role enforcement. Every workspace route goes through `need(...)`."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from .clock import now
from .config import get_settings
from .db import get_db
from .models import AuthToken, Membership, User, Workspace

ROLES = ("admin", "analyst", "reviewer", "sales")
INTERNAL = ("admin", "analyst", "reviewer")  # may see deals, evidence, drafts
EDITORS = ("admin", "analyst")
REVIEWERS = ("admin", "reviewer")


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    _, salt_hex, digest_hex = stored.split("$")
    candidate = hash_password(password, bytes.fromhex(salt_hex)).split("$")[2]
    return hmac.compare_digest(candidate, digest_hex)


def issue_token(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(AuthToken(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id,
                     expires_at=now() + timedelta(hours=get_settings().token_ttl_hours)))
    db.flush()
    return token


def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "authentication required")
    digest = hashlib.sha256(authorization[7:].strip().encode()).hexdigest()
    tok = db.get(AuthToken, digest)
    if tok is None or tok.expires_at <= now():
        raise HTTPException(401, "session expired or invalid")
    user = db.get(User, tok.user_id)
    if user is None:
        raise HTTPException(401, "session expired or invalid")
    return user


@dataclass
class Ctx:
    db: Session
    user: User
    ws: Workspace
    role: str


def need(*roles: str):
    """Dependency: caller must be a member of the workspace in the path, with one of `roles`.
    Non-members get 404 (the workspace's existence is not revealed); wrong role gets 403."""
    allowed = roles or ROLES

    def dep(wid: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Ctx:
        m = db.get(Membership, (wid, user.id))
        ws = db.get(Workspace, wid) if m else None
        if m is None or ws is None:
            raise HTTPException(404, "not found")
        if m.role not in allowed:
            raise HTTPException(403, f"role '{m.role}' is not permitted to do this")
        return Ctx(db, user, ws, m.role)

    return dep


def owned(ctx: Ctx, model, record_id: str):
    """Fetch a record by id, scoped to the caller's workspace. A guessed id from another workspace is a 404."""
    row = ctx.db.get(model, record_id)
    if row is None or getattr(row, "workspace_id", None) != ctx.ws.id:
        raise HTTPException(404, "not found")
    return row


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(name: str, limit: int, per_seconds: int):
    """Small in-memory limiter for unauthenticated endpoints (single-process deployments)."""

    def dep(request: Request) -> None:
        key = f"{name}:{request.client.host if request.client else 'unknown'}"
        q, t = _hits[key], time.monotonic()
        while q and q[0] <= t - per_seconds:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, "too many requests; try again shortly")
        q.append(t)

    return dep


def reset_rate_limits() -> None:
    _hits.clear()
