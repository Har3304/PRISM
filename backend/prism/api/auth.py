from __future__ import annotations

import hashlib
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import __version__
from ..config import get_settings
from ..db import get_db
from ..llm import provider as llm
from ..models import AuthToken, Membership, User, Workspace
from ..schemas import Appearance, LoginIn, RegisterIn, WorkspaceIn
from ..security import current_user, hash_password, issue_token, rate_limit, verify_password
from ..services import demo
from ..util import audit

router = APIRouter(prefix="/api")


def me_view(db: Session, user: User) -> dict:
    rows = db.execute(select(Workspace, Membership.role).join(Membership, Membership.workspace_id == Workspace.id)
                      .where(Membership.user_id == user.id).order_by(Workspace.created_at)).all()
    return {"user": {"id": user.id, "email": user.email, "display_name": user.display_name, "is_demo": user.is_demo},
            "appearance": user.appearance,
            "workspaces": [{"id": w.id, "name": w.name, "kind": w.kind, "mode": w.mode, "role": role, "appearance": w.appearance} for w, role in rows]}


@router.get("/system")
def system() -> dict:
    s = get_settings()
    return {"name": "PRISM", "version": __version__, "llm": llm.status(s),
            "database": "postgresql" if s.database_url.startswith("postgresql") else "sqlite"}


@router.post("/auth/register", status_code=201, dependencies=[Depends(rate_limit("register", 20, 60))])
def register(body: RegisterIn, db: Session = Depends(get_db)) -> dict:
    email = body.email.lower()
    if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
        raise HTTPException(409, "an account with this email already exists")
    user = User(email=email, display_name=body.display_name, password_hash=hash_password(body.password))
    ws = Workspace(name=body.workspace_name, kind="fresh")  # fresh workspaces start empty: no sample records
    db.add_all([user, ws])
    db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=user.id, role="admin"))
    audit(db, ws.id, user.id, "workspace.created", f"workspace:{ws.id}", kind="fresh")
    token = issue_token(db, user)
    db.commit()
    return {"token": token, **me_view(db, user)}


@router.post("/auth/login", dependencies=[Depends(rate_limit("login", 20, 60))])
def login(body: LoginIn, db: Session = Depends(get_db)) -> dict:
    user = db.scalars(select(User).where(User.email == body.email.lower())).first()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "email or password is incorrect")
    token = issue_token(db, user)
    db.commit()
    return {"token": token, **me_view(db, user)}


@router.post("/auth/logout", status_code=204)
def logout(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> None:
    if authorization and authorization.lower().startswith("bearer "):
        tok = db.get(AuthToken, hashlib.sha256(authorization[7:].strip().encode()).hexdigest())
        if tok:
            db.delete(tok)
            db.commit()


@router.post("/demo/session", status_code=201, dependencies=[Depends(rate_limit("demo", 30, 60))])
def demo_session(db: Session = Depends(get_db)) -> dict:
    """Public demo entry: a throwaway user and an isolated workspace with synthetic records."""
    user = User(email=f"demo-{secrets.token_hex(8)}@demo.invalid", display_name="Demo analyst", is_demo=True)
    ws = Workspace(name="Demo workspace (synthetic data)", kind="demo")
    db.add_all([user, ws])
    db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=user.id, role="admin"))
    demo.seed(db, ws, user.id)
    audit(db, ws.id, user.id, "workspace.created", f"workspace:{ws.id}", kind="demo")
    token = issue_token(db, user)
    db.commit()
    return {"token": token, **me_view(db, user)}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return me_view(db, user)


@router.put("/me/appearance")
def set_my_appearance(body: Appearance | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Personal appearance. `null` clears it so the workspace default applies again."""
    user.appearance = body.model_dump() if body else None
    db.commit()
    return {"appearance": user.appearance}


@router.post("/workspaces", status_code=201)
def create_workspace(body: WorkspaceIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if user.is_demo:
        raise HTTPException(403, "demo sessions cannot create workspaces; create an account first")
    ws = Workspace(name=body.name, kind="fresh", currency=body.currency)
    db.add(ws)
    db.flush()
    db.add(Membership(workspace_id=ws.id, user_id=user.id, role="admin"))
    audit(db, ws.id, user.id, "workspace.created", f"workspace:{ws.id}", kind="fresh")
    db.commit()
    return me_view(db, user)
