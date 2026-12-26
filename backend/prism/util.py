from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from .models import AuditLog

_SECRET_KEY = re.compile(r"(token|secret|password|passwd|api[_-]?key|authorization|cookie)", re.I)
_SECRET_VAL = re.compile(r"(hf_[A-Za-z0-9]{8,}|gsk_[A-Za-z0-9]{8,}|sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,})")


def canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def sha(obj: Any) -> str:
    data = obj if isinstance(obj, str) else canon(obj)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def dstr(value: Decimal | None) -> str | None:
    """Exact decimal as a plain string (no exponent, no float). Presentation rounding happens in the UI."""
    if value is None:
        return None
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def sanitize(value: Any, depth: int = 0) -> Any:
    """Redact secrets and bound size before anything is logged or stored in a trace."""
    if depth > 6:
        return "[truncated]"
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:60]:
            out[str(k)] = "[redacted]" if _SECRET_KEY.search(str(k)) else sanitize(v, depth + 1)
        return out
    if isinstance(value, list | tuple):
        return [sanitize(v, depth + 1) for v in list(value)[:60]]
    if isinstance(value, Decimal):
        return dstr(value)
    if isinstance(value, str):
        text = _SECRET_VAL.sub("[redacted]", value)
        return text if len(text) <= 600 else text[:600] + "...[truncated]"
    if isinstance(value, int | float | bool) or value is None:
        return value
    return str(value)


def audit(db: Session, ws_id: str, actor_id: str | None, action: str, subject: str, **detail: Any) -> None:
    db.add(
        AuditLog(
            workspace_id=ws_id,
            actor_id=actor_id,
            actor_kind="human" if actor_id else "system",
            action=action,
            subject=subject,
            detail=sanitize(detail),
        )
    )
