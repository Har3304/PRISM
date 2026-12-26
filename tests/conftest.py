"""Shared fixtures. Every test gets its own SQLite file, created by the real migrations."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
CASE = json.loads((ROOT / "spec" / "ACCEPTANCE_CASE.json").read_text(encoding="utf-8"))
PASSWORD = "test-only-" + "x" * 12  # throwaway value for local test accounts


class Api:
    """Thin authenticated client for one user."""

    def __init__(self, client: TestClient, token: str, me: dict):
        self.c, self.token, self.me = client, token, me
        self.h = {"Authorization": f"Bearer {token}"}
        self.wid = me["workspaces"][0]["id"] if me["workspaces"] else None

    def url(self, path: str, wid: str | None = None) -> str:
        return path if path.startswith("/api/") else f"/api/w/{wid or self.wid}{path}"

    def get(self, path, wid=None, **kw):
        return self.c.get(self.url(path, wid), headers=self.h, **kw)

    def post(self, path, json=None, wid=None, headers=None, **kw):
        return self.c.post(self.url(path, wid), json=json, headers={**self.h, **(headers or {})}, **kw)

    def patch(self, path, json=None, wid=None):
        return self.c.patch(self.url(path, wid), json=json, headers=self.h)

    def put(self, path, json=None, wid=None):
        return self.c.put(self.url(path, wid), json=json, headers=self.h)

    def ok(self, resp, code=(200, 201, 202)):
        assert resp.status_code in (code if isinstance(code, tuple) else (code,)), f"{resp.status_code}: {resp.text[:400]}"
        return resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PRISM_DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("PRISM_FRONTEND_DIST", str(tmp_path / "no-dist"))
    monkeypatch.setenv("PRISM_LLM_PROVIDER", "none")
    from prism import db
    from prism.api import review
    from prism.app import create_app
    from prism.llm import provider
    from prism.security import reset_rate_limits

    db.init_engine()
    reset_rate_limits()
    provider.reset_cooldowns()
    review.provider_override.clear()
    with TestClient(create_app(run_scheduler=False)) as c:
        yield c
    review.provider_override.clear()
    db.engine().dispose()


@pytest.fixture()
def register(client):
    n = {"i": 0}

    def make(name: str = "user") -> Api:
        n["i"] += 1
        r = client.post("/api/auth/register", json={"email": f"{name}{n['i']}@example.test", "password": PASSWORD,
                                                    "display_name": name.title(), "workspace_name": f"{name} workspace"})
        assert r.status_code == 201, r.text
        body = r.json()
        return Api(client, body["token"], body)

    return make


@pytest.fixture()
def demo(client) -> Api:
    r = client.post("/api/demo/session")
    assert r.status_code == 201, r.text
    return Api(client, r.json()["token"], r.json())


# ---- independent fixture builders (deliberately NOT importing the application's demo generator) ----
COMPETITOR = "Acme Rival"


def page(footer: str, team_price, unit: str = "seat", period: str = "month", solo_price=9) -> str:
    return (f"<html><body><nav><a>Home</a><a>Pricing</a></nav><main><h1>Pricing</h1><ul>"
            f"<li>Solo: ${solo_price} per {unit} per month</li><li>Team: ${team_price} per {unit} per {period}</li></ul></main>"
            f"<footer>{footer}</footer></body></html>")


def deals_csv(deals, competitor: str = COMPETITOR) -> str:
    lines = ["external_id,name,competitor,plan,segment,amount,currency,stage"]
    for i, (plan, amount) in enumerate(deals, start=1):
        lines.append(f"T{i:02d},Deal {i},{competitor},{plan},{'SMB' if plan == 'Solo' else 'Mid'},{amount},USD,open")
    return "\n".join(lines) + "\n"


def build_case(api: Api, snapshots=None, deals=None, through: str = "card") -> dict:
    """Load the acceptance inputs through the public API into a fresh workspace and run the pipeline."""
    snapshots = snapshots if snapshots is not None else CASE["inputs"]["snapshots"]
    deals = deals if deals is not None else CASE["inputs"]["deals"]
    src = api.ok(api.post("/sources", {"competitor": COMPETITOR, "name": "Acme pricing page", "kind": "snapshot"}))
    batch = api.ok(api.post("/imports/deals/preview", {"filename": "deals.csv", "content": deals_csv(deals)}))
    api.ok(api.post(f"/imports/{batch['id']}/commit"))
    for i, snap in enumerate(snapshots):
        footer, price = snap[0], snap[1]
        extra = snap[2] if len(snap) > 2 else {}
        api.ok(api.post(f"/sources/{src['id']}/documents", {"content": page(footer, price, **extra), "content_type": "html",
                                                            "effective_date": f"2026-11-{10 + i:02d}"}))
    run = api.ok(api.post("/runs", {"source_id": src["id"], "through": through, "wait": True}))
    changes = api.ok(api.get("/changes"))
    material = [c for c in changes if c["classification"] == "material"]
    return {"source": src, "run": run, "changes": changes, "material": material}
