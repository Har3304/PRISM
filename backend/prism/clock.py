"""Single time source so expiry logic can be tested deterministically."""
from __future__ import annotations

from datetime import UTC, datetime


def now() -> datetime:
    """Naive UTC timestamp (SQLite does not keep tzinfo; every stored time is UTC)."""
    return datetime.now(UTC).replace(tzinfo=None)


def iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.replace(microsecond=0).isoformat() + "Z"
