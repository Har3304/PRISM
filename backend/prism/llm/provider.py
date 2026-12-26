"""Model provider adapter (OpenAI-compatible chat endpoint).

Supported: Hugging Face inference router (first choice), Groq, Ollama, and a replay provider that returns
scripted responses for tests/demos (always labelled `replay`, never `model`).
Keys stay server-side. Unknown prices are reported as unknown (None), never guessed.
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import httpx

from ..config import Settings

DEFAULT_BASE = {
    "huggingface": "https://router.huggingface.co/v1",
    "groq": "https://api.groq.com/openai/v1",
    "ollama": "http://127.0.0.1:11434/v1",
}
_cooldown_until: dict[str, float] = {}


class ProviderError(Exception):
    pass


class BudgetExceeded(ProviderError):
    pass


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    usage_estimated: bool
    latency_ms: int
    cost: Decimal | None  # None = unknown price
    origin: str = "model"


@dataclass
class Budget:
    """Per-run ceiling on tokens and cost. Checked before each call and updated after."""

    max_tokens: int
    max_cost: Decimal | None
    tokens: int = 0
    cost: Decimal = Decimal(0)
    cost_known: bool = True
    calls: int = 0

    def check(self) -> None:
        if self.tokens >= self.max_tokens:
            raise BudgetExceeded(f"token ceiling reached ({self.tokens}/{self.max_tokens})")
        if self.max_cost is not None and self.cost_known and self.cost >= self.max_cost:
            raise BudgetExceeded(f"cost ceiling reached ({self.cost}/{self.max_cost} USD)")

    def add(self, r: LLMResult) -> None:
        self.calls += 1
        self.tokens += r.prompt_tokens + r.completion_tokens
        if r.cost is None:
            self.cost_known = False
        else:
            self.cost += r.cost


@dataclass
class ChatProvider:
    name: str
    base_url: str
    model: str
    api_key: str = ""
    timeout_s: float = 30
    max_retries: int = 2
    cooldown_s: float = 60
    price_in: Decimal | None = None
    price_out: Decimal | None = None
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    origin: str = "model"

    def available(self) -> tuple[bool, str]:
        if not self.model:
            return False, "PRISM_LLM_MODEL is not set"
        if self.name in ("huggingface", "groq") and not self.api_key:
            return False, f"no API key configured for {self.name}"
        if _cooldown_until.get(self.name, 0) > time.monotonic():
            return False, f"{self.name} is cooling down after repeated failures"
        return True, "configured"

    def complete(self, messages: list[dict], max_tokens: int = 400) -> LLMResult:
        ok, why = self.available()
        if not ok:
            raise ProviderError(why)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "temperature": 0}
        last = "no attempt made"
        for attempt in range(self.max_retries + 1):
            started = time.monotonic()
            try:
                with httpx.Client(timeout=self.timeout_s, transport=self.transport) as client:
                    resp = client.post(self.base_url.rstrip("/") + "/chat/completions", headers=headers, json=payload)
                if resp.status_code in (429, 500, 502, 503, 504):
                    last = f"HTTP {resp.status_code}"
                elif resp.status_code >= 400:
                    raise ProviderError(f"{self.name} rejected the request (HTTP {resp.status_code})")
                else:
                    return self._parse(resp.json(), int((time.monotonic() - started) * 1000), messages)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = type(exc).__name__
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise ProviderError(f"{self.name} returned an unreadable response ({type(exc).__name__})") from exc
            if attempt < self.max_retries:
                self.sleep(min(0.5 * (2**attempt), 4))
        _cooldown_until[self.name] = time.monotonic() + self.cooldown_s
        raise ProviderError(f"{self.name} unavailable after {self.max_retries + 1} attempt(s): {last}")

    def _parse(self, data: dict, latency_ms: int, messages: list[dict]) -> LLMResult:
        text = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage") or {}
        estimated = "prompt_tokens" not in usage
        pt = int(usage.get("prompt_tokens") or sum(len(m["content"]) for m in messages) // 4)
        ct = int(usage.get("completion_tokens") or len(text) // 4)
        cost = None
        if self.price_in is not None and self.price_out is not None:
            cost = (Decimal(pt) * self.price_in + Decimal(ct) * self.price_out) / Decimal(1000)
        return LLMResult(text, self.name, str(data.get("model") or self.model), pt, ct, estimated, latency_ms, cost, self.origin)


@dataclass
class ReplayProvider:
    """Returns scripted responses in order. For tests and clearly labelled replay demos only."""

    responses: list[str]
    name: str = "replay"
    model: str = "scripted-replay"
    origin: str = "replay"
    i: int = field(default=0)

    def available(self) -> tuple[bool, str]:
        return True, "scripted replay (not a live model)"

    def complete(self, messages: list[dict], max_tokens: int = 400) -> LLMResult:
        if self.i >= len(self.responses):
            raise ProviderError("replay script exhausted")
        text = self.responses[self.i]
        self.i += 1
        if text == "__TIMEOUT__":
            raise ProviderError("replay: simulated provider timeout")
        return LLMResult(text, self.name, self.model, sum(len(m["content"]) for m in messages) // 4, len(text) // 4, True, 0, Decimal(0), "replay")


def reset_cooldowns() -> None:
    _cooldown_until.clear()


def from_settings(s: Settings) -> ChatProvider | ReplayProvider | None:
    if s.llm_provider in ("", "none"):
        return None
    if s.llm_provider == "replay":
        path = Path(s.llm_base_url)
        return ReplayProvider(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else None
    if s.llm_provider not in DEFAULT_BASE:
        return None
    return ChatProvider(
        name=s.llm_provider, base_url=s.llm_base_url or DEFAULT_BASE[s.llm_provider], model=s.llm_model, api_key=s.llm_api_key,
        timeout_s=s.llm_timeout_s, max_retries=s.llm_max_retries, cooldown_s=s.llm_cooldown_s,
        price_in=s.llm_price_in, price_out=s.llm_price_out,
    )


def status(s: Settings) -> dict:
    """Honest capability report for the UI: what is configured, never whether it 'works' unless it was called."""
    p = from_settings(s)
    if p is None:
        return {"provider": s.llm_provider, "configured": False, "reason": "no provider configured (PRISM_LLM_PROVIDER=none)",
                "model": None, "price_known": False, "origin": None}
    ok, why = p.available()
    known = isinstance(p, ChatProvider) and p.price_in is not None and p.price_out is not None
    return {"provider": p.name, "configured": ok, "reason": why, "model": p.model or None, "price_known": known, "origin": p.origin,
            "limits": {"timeout_s": s.llm_timeout_s, "max_retries": s.llm_max_retries, "max_tokens_per_run": s.llm_max_tokens_per_run,
                       "max_cost_per_run": str(s.llm_max_cost_per_run) if s.llm_max_cost_per_run is not None else None}}
