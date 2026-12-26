"""Typed request contracts. Unknown fields are rejected everywhere (extra='forbid')."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
PRESETS = ("neural-nexus", "porcelain", "blueprint", "copper-atelier", "orchid", "field-notes")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RegisterIn(Strict):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=10, max_length=200)
    display_name: str = Field(min_length=1, max_length=120)
    workspace_name: str = Field(min_length=1, max_length=120)


class LoginIn(Strict):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class WorkspaceIn(Strict):
    name: str = Field(min_length=1, max_length=120)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")


class Appearance(Strict):
    """Versioned appearance settings. Strictly validated: these values end up in CSS."""

    version: Literal[1] = 1
    preset: Literal["neural-nexus", "porcelain", "blueprint", "copper-atelier", "orchid", "field-notes"] = "orchid"
    scheme: Literal["system", "light", "dark"] = "dark"
    contrast: Literal["normal", "high"] = "normal"
    density: Literal["compact", "comfortable", "spacious"] = "comfortable"
    motion: Literal["system", "full", "reduced", "off"] = "system"
    font_scale: float = Field(default=1.0, ge=0.85, le=1.4)
    accent: str | None = None

    @field_validator("accent")
    @classmethod
    def _accent(cls, v: str | None) -> str | None:
        if v is not None and not HEX.match(v):
            raise ValueError("accent must be a #RRGGBB colour")
        return v.lower() if v else v


class PolicyIn(Strict):
    card_ttl_days: int | None = Field(default=None, ge=1, le=365)
    review_deadline_days: int | None = Field(default=None, ge=1, le=90)
    approval_ttl_hours: int | None = Field(default=None, ge=1, le=720)
    allow_self_approval: bool | None = None
    automation_allowlist: list[Literal["compute_exposure", "draft_card"]] | None = None
    fetch_allow_hosts: list[str] | None = Field(default=None, max_length=50)
    min_fetch_interval_minutes: int | None = Field(default=None, ge=15, le=10080)
    allow_model_data_sharing: bool | None = None

    @field_validator("fetch_allow_hosts")
    @classmethod
    def _hosts(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        for h in v:
            if not re.match(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$", h.lower()):
                raise ValueError(f"'{h}' is not a host name")
        return [h.lower() for h in v]


class SettingsIn(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    mode: Literal["offline", "assisted", "bounded"] | None = None
    policy: PolicyIn | None = None


class MemberIn(Strict):
    email: str = Field(max_length=254)
    role: Literal["admin", "analyst", "reviewer", "sales"]


class SourceIn(Strict):
    competitor: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["feed", "snapshot", "note"] = "snapshot"
    url: str | None = Field(default=None, max_length=2000)
    region: str = Field(default="global", min_length=1, max_length=40)
    license_note: str = Field(default="", max_length=300)
    fetch_interval_minutes: int | None = Field(default=None, ge=15, le=10080)

    @field_validator("url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        if v and not v.lower().startswith("https://"):
            raise ValueError("url must start with https://")
        return v or None


class DocumentIn(Strict):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    content: str = Field(min_length=1)
    content_type: Literal["html", "text"] = "text"
    effective_date: date | None = None


class RetractIn(Strict):
    reason: str = Field(min_length=3, max_length=300)


class GenerationIn(Strict):
    generation: int = Field(ge=1)


class FactCorrectionIn(Strict):
    amount: Decimal | None = Field(default=None, ge=0, le=Decimal("1e9"))
    plan: str | None = Field(default=None, min_length=1, max_length=80)
    billing_period: Literal["month", "quarter", "year"] | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")


class DealPatch(Strict):
    amount: Decimal | None = Field(default=None, ge=0, le=Decimal("1e12"))
    plan: str | None = Field(default=None, min_length=1, max_length=80)
    stage: Literal["open", "won", "lost"] | None = None
    segment: str | None = Field(default=None, max_length=80)


class ImportIn(Strict):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1)


class AssumptionsIn(Strict):
    stages: list[Literal["open", "won", "lost"]] = Field(default=["open"], min_length=1, max_length=3)
    match_region: bool = True
    overrides: dict[str, Literal["include", "exclude"]] = Field(default_factory=dict)


class CardPoint(Strict):
    text: str = Field(min_length=1, max_length=600)
    citation_fact_ids: list[str] = Field(min_length=1, max_length=6)


class CardPatch(Strict):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    talking_points: list[CardPoint] | None = Field(default=None, min_length=1, max_length=12)


class DecisionIn(Strict):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=500)


class ActionIn(Strict):
    action: Literal["compute_exposure", "draft_card"]


class RunIn(Strict):
    source_id: str = Field(min_length=1, max_length=32)
    through: Literal["analysis", "exposure", "card"] = "card"
    step_mode: bool = False
    wait: bool = False
    assumptions: AssumptionsIn | None = None


class AdvanceIn(Strict):
    steps: int | None = Field(default=1, ge=1, le=100)


class AskIn(Strict):
    question: str = Field(min_length=1, max_length=500)
    change_id: str | None = Field(default=None, max_length=32)


class DemoCaptureIn(Strict):
    team_price: Decimal = Field(ge=0, le=100000)
    billing_period: Literal["month", "year"] = "month"
    footer: str = Field(default="Northwind Desk Inc. Now hiring - see careers.", max_length=200)
