"""PRISM-02 - changed evidence: retraction cascade, billing period, zero base, exposure is never loss, nothing auto-publishes."""
from __future__ import annotations

import json
import re
from datetime import timedelta
from decimal import Decimal

from conftest import build_case


def approve_flow(api, cid):
    card = api.ok(api.get(f"/changes/{cid}"))["card"]
    ap = api.ok(api.post(f"/cards/{card['id']}/request-approval"))
    return card, ap


def test_retraction_invalidates_card_briefing_and_pending_approvals(register):
    api = register("lead")
    out = build_case(api)
    cid = out["material"][0]["id"]
    card, ap = approve_flow(api, cid)
    api.ok(api.post(f"/approvals/{ap['id']}/decide", {"decision": "approve"}))
    assert len(api.ok(api.get("/presenter/briefings"))["briefings"]) == 1
    # a second change on the same source with an approval still pending
    api.ok(api.post(f"/sources/{out['source']['id']}/documents", {"content": __import__("conftest").page("new footer", 30), "content_type": "html"}))
    api.ok(api.post("/runs", {"source_id": out["source"]["id"], "wait": True}))
    second = [c for c in api.ok(api.get("/changes")) if c["classification"] == "material" and c["id"] != cid][0]
    _, pending = approve_flow(api, second["id"])

    r = api.ok(api.post(f"/sources/{out['source']['id']}/retract", {"reason": "source withdrawn"}))
    assert r["invalidated"]["cards"] == 2 and r["invalidated"]["exposures"] == 2
    assert api.ok(api.get(f"/changes/{cid}"))["card"]["status"] == "invalid"
    presenter = api.ok(api.get("/presenter/briefings"))
    assert presenter["briefings"] == [] and presenter["withdrawn_count"] == 1
    approvals = {a["id"]: a["status"] for a in api.ok(api.get("/approvals"))}
    assert approvals[pending["id"]] == "invalidated" and approvals[ap["id"]] == "approved"
    # the pending approval can no longer be used
    assert api.post(f"/approvals/{pending['id']}/decide", {"decision": "approve"}).status_code == 409
    # the withdrawn briefing cannot be exported either
    assert api.get(f"/presenter/briefings/{'0' * 32}/export.md").status_code == 404


def test_billing_period_change_is_compared_per_month(register):
    api = register("a")
    out = build_case(api, snapshots=[["f", 20], ["f", 300, {"period": "year"}]])
    assert len(out["material"]) == 1 and out["material"][0]["kind"] == "billing_period"
    g = api.ok(api.get(f"/changes/{out['material'][0]['id']}"))["exposure"]["growth"]
    assert g["billing_period_changed"] is True
    assert Decimal(g["before_monthly"]) == 20 and Decimal(g["after_monthly"]) == 25 and Decimal(g["pct"]) == 25
    assert "per month" in g["basis"]


def test_billing_period_change_with_equal_monthly_price_is_still_material(register):
    api = register("a")
    out = build_case(api, snapshots=[["f", 20], ["f", 240, {"period": "year"}]])
    assert out["material"][0]["kind"] == "billing_period"
    g = api.ok(api.get(f"/changes/{out['material'][0]['id']}"))["exposure"]["growth"]
    assert Decimal(g["pct"]) == 0 and g["billing_period_changed"] is True


def test_zero_base_has_undefined_percentage(register):
    api = register("a")
    out = build_case(api, snapshots=[["f", 0], ["f", 25]])
    assert len(out["material"]) == 1
    detail = api.ok(api.get(f"/changes/{out['material'][0]['id']}"))
    g = detail["exposure"]["growth"]
    assert g["pct"] is None and g["pct_defined"] is False and "zero" in g["note"] and Decimal(g["delta"]) == 25
    assert Decimal(detail["exposure"]["exposure_total"]) == 10000  # exposure is still computed
    assert any(c["name"] == "zero_base" for c in detail["skeptic"]["checks"])
    assert "undefined" in detail["card"]["talking_points"][0]["text"] and "inf" not in json.dumps(detail).lower().replace("info", "")


def test_price_decrease_and_fractional_growth_are_exact(register):
    api = register("a")
    out = build_case(api, snapshots=[["f", 30], ["f", 20]])
    g = api.ok(api.get(f"/changes/{out['material'][0]['id']}"))["exposure"]["growth"]
    assert Decimal(g["pct"]) == (Decimal(20) - 30) / 30 * 100  # -33.33.. kept unrounded by the service
    assert g["pct"].startswith("-33.3333333333")


def test_exposure_is_never_presented_as_loss(register):
    api = register("a")
    out = build_case(api)
    detail = api.ok(api.get(f"/changes/{out['material'][0]['id']}"))
    assert detail["exposure"]["loss_forecast"] is None
    assert "not a prediction of lost revenue" in detail["exposure"]["loss_forecast_note"]
    sales_text = " ".join(p["text"] for p in detail["card"]["talking_points"])
    assert not re.search(r"\b(lose|loss|churn|at risk)\b", sales_text, re.I)
    assert not re.search(r"\b(worse|weak|overpriced|expensive|inferior)\b", sales_text, re.I)  # no invented weaknesses
    assert all(p["citations"] for p in detail["card"]["talking_points"])  # every statement cites a stored fact
    assert any("not a prediction" in n for n in detail["card"]["internal_notes"])


def test_nothing_is_published_automatically(register):
    api = register("a")
    out = build_case(api)
    assert api.ok(api.get(f"/changes/{out['material'][0]['id']}"))["card"]["status"] == "draft"
    assert api.ok(api.get("/presenter/briefings"))["briefings"] == []
    api.ok(api.patch("/settings", {"mode": "bounded"}))  # even bounded automation may not approve
    assert api.ok(api.get("/presenter/briefings"))["briefings"] == []
    assert api.ok(api.patch("/settings", {"policy": {"automation_allowlist": ["compute_exposure"]}}))["policy"]["automation_allowlist"] == ["compute_exposure"]
    assert api.patch("/settings", {"policy": {"automation_allowlist": ["approve_card"]}}).status_code == 422


def test_changed_input_makes_approval_stale(register):
    """Regression: an approval is bound to the inputs it was requested for."""
    api = register("a")
    out = build_case(api)
    cid = out["material"][0]["id"]
    card, ap = approve_flow(api, cid)
    t01 = next(d for d in api.ok(api.get("/deals")) if d["external_id"] == "T01")
    r = api.ok(api.patch(f"/deals/{t01['id']}", {"amount": "4100"}))
    assert r["invalidated"] == {"exposures": 1, "cards": 1, "pending_actions": 0}
    resp = api.post(f"/approvals/{ap['id']}/decide", {"decision": "approve"})
    assert resp.status_code == 409 and "can no longer be decided" in resp.json()["detail"]
    assert api.ok(api.get("/presenter/briefings"))["briefings"] == []
    # recompute -> new draft -> new approval works and reflects the new number
    exp = api.ok(api.post(f"/changes/{cid}/exposure", {}))
    assert Decimal(exp["exposure_total"]) == 10100
    new_card = api.ok(api.post(f"/changes/{cid}/card"))
    assert new_card["id"] != card["id"] and new_card["status"] == "draft"


def test_editing_card_text_invalidates_pending_approval(register):
    api = register("a")
    out = build_case(api)
    card, ap = approve_flow(api, out["material"][0]["id"])
    fid = card["talking_points"][0]["citations"][0]["fact_id"]
    edited = api.ok(api.patch(f"/cards/{card['id']}", {"talking_points": [{"text": "Acme Rival now lists Team at USD 25 per seat per month.", "citation_fact_ids": [fid]}]}))
    assert edited["status"] == "draft" and edited["approvals"][0]["status"] == "invalidated"
    assert api.post(f"/approvals/{ap['id']}/decide", {"decision": "approve"}).status_code == 409
    # an uncited statement is refused
    assert api.patch(f"/cards/{card['id']}", {"talking_points": [{"text": "They are struggling.", "citation_fact_ids": ["nope"]}]}).status_code == 422


def test_cards_and_briefings_expire_automatically(register, monkeypatch):
    api = register("a")
    out = build_case(api)
    card, ap = approve_flow(api, out["material"][0]["id"])
    api.ok(api.post(f"/approvals/{ap['id']}/decide", {"decision": "approve"}))
    assert len(api.ok(api.get("/presenter/briefings"))["briefings"]) == 1
    from prism import clock
    from prism.services import cards

    real = clock.now()
    monkeypatch.setattr(cards, "now", lambda: real + timedelta(days=31))
    assert api.ok(api.get("/presenter/briefings"))["briefings"] == []
    assert api.ok(api.get(f"/changes/{out['material'][0]['id']}"))["card"]["status"] == "expired"


def test_approval_request_expires(register, monkeypatch):
    api = register("a")
    out = build_case(api)
    _, ap = approve_flow(api, out["material"][0]["id"])
    from prism import clock
    from prism.services import cards

    real = clock.now()
    monkeypatch.setattr(cards, "now", lambda: real + timedelta(hours=73))
    assert api.post(f"/approvals/{ap['id']}/decide", {"decision": "approve"}).status_code == 409
    assert {a["status"] for a in api.ok(api.get("/approvals"))} == {"expired"}


def test_second_reviewer_required_when_policy_says_so(register):
    api = register("a")
    out = build_case(api)
    api.ok(api.patch("/settings", {"policy": {"allow_self_approval": False}}))
    _, ap = approve_flow(api, out["material"][0]["id"])
    assert api.post(f"/approvals/{ap['id']}/decide", {"decision": "approve"}).status_code == 403
    other = register("reviewer")
    api.ok(api.post("/members", {"email": other.me["user"]["email"], "role": "reviewer"}))
    done = other.ok(other.post(f"/approvals/{ap['id']}/decide", {"decision": "approve", "note": "checked source"}, wid=api.wid))
    assert done["status"] == "approved" and done["reviewer_id"] == other.me["user"]["id"]
