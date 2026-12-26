"""Deal import: preview -> commit -> revert. Rows are validated one by one; rejects carry a reason."""
from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Deal, ImportBatch, Workspace
from ..util import dstr, sha
from .pipeline import DomainError

REQUIRED = ("external_id", "competitor", "plan", "amount")
OPTIONAL = ("name", "segment", "region", "currency", "stage", "owner")
MAX_ROWS = 5000
MAX_FIELD = 200


def _clean(value: str | None) -> str:
    return (value or "").strip()[:MAX_FIELD]


def parse(ws: Workspace, content: str, existing: set[str]) -> list[dict]:
    try:
        reader = csv.DictReader(io.StringIO(content, newline=""))
        header = [h.strip().lower() for h in (reader.fieldnames or [])]
    except csv.Error as exc:
        raise DomainError(f"not a readable CSV file: {exc}") from exc
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        raise DomainError(f"missing required column(s): {', '.join(missing)}. Required: {', '.join(REQUIRED)}")
    rows: list[dict] = []
    seen: set[str] = set()
    try:
        for line, raw in enumerate(reader, start=2):
            if len(rows) >= MAX_ROWS:
                raise DomainError(f"file has more than {MAX_ROWS} rows")
            r = {(k or "").strip().lower(): _clean(v if isinstance(v, str) else "") for k, v in raw.items() if k}
            data = {k: r.get(k, "") for k in REQUIRED + OPTIONAL}
            data["currency"] = (data["currency"] or ws.currency).upper()
            data["stage"] = (data["stage"] or "open").lower()
            data["region"] = data["region"] or "global"
            data["name"] = data["name"] or data["external_id"]
            reason = None
            if not data["external_id"]:
                reason = "external_id is empty"
            elif not data["competitor"] or not data["plan"]:
                reason = "competitor and plan are required"
            elif data["stage"] not in ("open", "won", "lost"):
                reason = f"stage '{data['stage']}' is not one of open, won, lost"
            elif len(data["currency"]) != 3 or not data["currency"].isalpha():
                reason = f"currency '{data['currency']}' is not a 3-letter code"
            else:
                try:
                    amount = Decimal(data["amount"].replace(",", ""))
                    if not amount.is_finite() or amount < 0:
                        reason = "amount must be a non-negative number"
                    elif amount > Decimal("1e12"):
                        reason = "amount is implausibly large"
                    else:
                        data["amount"] = dstr(amount) or "0"
                except InvalidOperation:
                    reason = f"amount '{data['amount'][:30]}' is not a number"
            if reason:
                rows.append({"line": line, "action": "reject", "reason": reason, "data": data})
            elif data["external_id"] in seen:
                rows.append({"line": line, "action": "duplicate", "reason": "external_id repeated in this file; first occurrence kept", "data": data})
            else:
                seen.add(data["external_id"])
                rows.append({"line": line, "action": "update" if data["external_id"] in existing else "create", "reason": "", "data": data})
    except csv.Error as exc:
        raise DomainError(f"CSV parse error: {exc}") from exc
    if not rows:
        raise DomainError("file has a header but no rows")
    return rows


def preview(db: Session, ws: Workspace, user_id: str, filename: str, content: str) -> ImportBatch:
    existing = set(db.scalars(select(Deal.external_id).where(Deal.workspace_id == ws.id)))
    batch = ImportBatch(workspace_id=ws.id, filename=filename[:200], sha256=sha(content), rows=parse(ws, content, existing), created_by=user_id)
    db.add(batch)
    db.flush()
    return batch


def commit(db: Session, batch: ImportBatch) -> dict:
    if batch.status != "preview":
        raise DomainError(f"import is already '{batch.status}'", 409)
    undo: list[dict] = []
    counts = {"created": 0, "updated": 0}
    for row in batch.rows:
        if row["action"] not in ("create", "update"):
            continue
        d = row["data"]
        deal = db.scalars(select(Deal).where(Deal.workspace_id == batch.workspace_id, Deal.external_id == d["external_id"])).first()
        fields = {"name": d["name"], "competitor": d["competitor"], "plan": d["plan"], "segment": d["segment"], "region": d["region"],
                  "amount": Decimal(d["amount"]), "currency": d["currency"], "stage": d["stage"], "owner": d["owner"]}
        if deal is None:
            deal = Deal(workspace_id=batch.workspace_id, external_id=d["external_id"], import_batch_id=batch.id, **fields)
            db.add(deal)
            undo.append({"external_id": d["external_id"], "prior": None})
            counts["created"] += 1
        else:
            undo.append({"external_id": d["external_id"], "prior": {k: (dstr(getattr(deal, k)) if k == "amount" else getattr(deal, k)) for k in fields}})
            for k, v in fields.items():
                setattr(deal, k, v)
            counts["updated"] += 1
    batch.undo, batch.status = undo, "committed"
    db.flush()
    return counts


def revert(db: Session, batch: ImportBatch) -> dict:
    """Undo a committed import: created deals are removed, updated deals get their previous values back."""
    if batch.status != "committed":
        raise DomainError("only a committed import can be reverted", 409)
    counts = {"removed": 0, "restored": 0}
    for u in batch.undo:
        deal = db.scalars(select(Deal).where(Deal.workspace_id == batch.workspace_id, Deal.external_id == u["external_id"])).first()
        if deal is None:
            continue
        if u["prior"] is None:
            db.delete(deal)
            counts["removed"] += 1
        else:
            for k, v in u["prior"].items():
                setattr(deal, k, Decimal(v) if k == "amount" else v)
            counts["restored"] += 1
    batch.status = "reverted"
    db.flush()
    return counts


def summary(batch: ImportBatch) -> dict:
    counts: dict[str, int] = {}
    for r in batch.rows:
        counts[r["action"]] = counts.get(r["action"], 0) + 1
    return {"id": batch.id, "filename": batch.filename, "status": batch.status, "counts": counts, "rows": batch.rows}
