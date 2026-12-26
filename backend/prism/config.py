"""Environment-driven settings. No secrets have defaults; nothing is required to run offline."""
from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _dec(name: str) -> Decimal | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


@dataclass(frozen=True)
class Settings:
    database_url: str
    host: str
    port: int
    scheduler: bool
    max_upload_bytes: int
    token_ttl_hours: int
    llm_provider: str
    llm_model: str
    llm_base_url: str
    llm_api_key: str
    llm_timeout_s: float
    llm_max_retries: int
    llm_cooldown_s: float
    llm_max_tokens_per_run: int
    llm_max_cost_per_run: Decimal | None
    llm_price_in: Decimal | None
    llm_price_out: Decimal | None
    frontend_dist: Path


def get_settings() -> Settings:
    _load_dotenv(ROOT / ".env")
    env = os.environ.get
    return Settings(
        database_url=env("PRISM_DATABASE_URL", f"sqlite:///{(ROOT / 'data' / 'prism.db').as_posix()}"),
        host=env("PRISM_HOST", "127.0.0.1"),
        port=int(env("PRISM_PORT", "8000")),
        scheduler=env("PRISM_SCHEDULER", "1") == "1",
        max_upload_bytes=int(env("PRISM_MAX_UPLOAD_BYTES", str(1024 * 1024))),
        token_ttl_hours=int(env("PRISM_TOKEN_TTL_HOURS", "72")),
        llm_provider=env("PRISM_LLM_PROVIDER", "none").strip().lower() or "none",
        llm_model=env("PRISM_LLM_MODEL", "").strip(),
        llm_base_url=env("PRISM_LLM_BASE_URL", "").strip(),
        llm_api_key=env("PRISM_LLM_API_KEY", "").strip(),
        llm_timeout_s=float(env("PRISM_LLM_TIMEOUT_S", "30")),
        llm_max_retries=int(env("PRISM_LLM_MAX_RETRIES", "2")),
        llm_cooldown_s=float(env("PRISM_LLM_COOLDOWN_S", "60")),
        llm_max_tokens_per_run=int(env("PRISM_LLM_MAX_TOKENS_PER_RUN", "6000")),
        llm_max_cost_per_run=_dec("PRISM_LLM_MAX_COST_PER_RUN"),
        llm_price_in=_dec("PRISM_LLM_PRICE_IN_PER_1K"),
        llm_price_out=_dec("PRISM_LLM_PRICE_OUT_PER_1K"),
        frontend_dist=Path(env("PRISM_FRONTEND_DIST", str(ROOT / "frontend" / "dist"))),
    )
