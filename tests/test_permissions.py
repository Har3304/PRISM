"""PRISM-04 - tenant isolation and role boundaries, at every kind of endpoint."""
from __future__ import annotations

import json

import pytest

from conftest import build_case


@pytest.fixture()
def two_tenants(register):
    a, b = register("alice"), register("bob")
    out = build_case(a)
    cid = out["material"][0]["id"]
    card = a.ok(a.get(f"/changes/{cid}"))["card"]
    ap = a.ok(a.post(f"/cards/{card['id']}/request-approval"))
    a.ok(a.post(f"/approvals/{ap['id']}/decide", {"decision": "approve"}))
    briefing = a.ok(a.get("/presenter/briefings"))["briefings"][0]
    deal = a.ok(a.get("/deals"))[0]
    detail = a.ok(a.get(f"/sources/{out['source']['id']}"))
    ids = {"change": cid, "card": card["id"], "approval": ap["id"], "briefing": briefing["id"], "deal": deal["id"], "source": out["source"]["id"],
           "run": out["run"]["id"], "fact": detail["facts"][0]["id"]}
    return a, b, ids


def test_guessing_another_workspaces_url_is_404(two_tenants):
    a, b, ids = two_tenants
    for path in ("/overview", "/changes", "/deals", "/cards", "/sources", "/runs", "/history", "/presenter/briefings", "/metrics", "/members"):
        assert b.get(path, wid=a.wid).status_code == 404, path


def test_guessing_record_ids_from_own_workspace_is_404(two_tenants):
    """Bob is a legitimate admin of his own workspace and knows Alice's record ids. He still gets nothing."""
    a, b, ids = two_tenants
    gets = [f"/changes/{ids['change']}", f"/changes/{ids['change']}/export.json", f"/changes/{ids['change']}/export.csv", f"/sources/{ids['source']}",
            f"/runs/{ids['run']}", f"/runs/{ids['run']}/trace", f"/runs/{ids['run']}/events", f"/presenter/briefings/{ids['briefing']}/export.md"]
    for path in gets:
        r = b.get(path)
        assert r.status_code == 404, (path, r.status_code)
        assert "Acme" not in r.text and "10000" not in r.text
    posts = [(f"/changes/{ids['change']}/exposure", {}), (f"/changes/{ids['change']}/exposure/preview", {}), (f"/changes/{ids['change']}/card", None),
             (f"/cards/{ids['card']}/request-approval", None), (f"/approvals/{ids['approval']}/decide", {"decision": "approve"}),
             (f"/sources/{ids['source']}/retract", {"reason": "malicious"}), (f"/sources/{ids['source']}/documents", {"content": "x"}),
             (f"/runs/{ids['run']}/cancel", None), (f"/facts/{ids['fact']}/correct", {"amount": "1"}), (f"/changes/{ids['change']}/actions", {"action": "draft_card"}),
             ("/runs", {"source_id": ids["source"]}), ("/ask", {"question": "Which deals depend on the new Team price?", "change_id": ids["change"]})]
    for path, body in posts:
        assert b.post(path, body).status_code == 404, path
    assert b.patch(f"/deals/{ids['deal']}", {"amount": "1"}).status_code == 404
    assert b.patch(f"/cards/{ids['card']}", {"title": "x"}).status_code == 404
    # and Alice's data is untouched
    assert a.ok(a.get(f"/sources/{ids['source']}"))["status"] == "active"
    assert a.ok(a.get(f"/changes/{ids['change']}"))["card"]["status"] == "approved"


def test_ask_cannot_reach_other_workspace_through_tool_arguments(two_tenants):
    a, b, ids = two_tenants
    from prism.db import new_session
    from prism.models import Workspace
    from prism.services import ask

    db = new_session()
    try:
        bob_ws = db.get(Workspace, b.wid)
        assert ask.tool_get_change(db, bob_ws, {"change_id": ids["change"]})[0] == {"found": False}
        assert ask.tool_get_source_status(db, bob_ws, {"source_id": ids["source"]})[0] == {"found": False}
        assert ask.tool_compute_exposure(db, bob_ws, {"change_id": ids["change"]})[0] == {"error": "change not found"}
        assert ask.tool_find_deals(db, bob_ws, {"competitor": "Acme Rival", "plan": "Team"})[0]["count"] == 0
    finally:
        db.close()


def test_unauthenticated_requests_are_rejected(client, two_tenants):
    a, _, ids = two_tenants
    for path in (f"/api/w/{a.wid}/changes", f"/api/w/{a.wid}/changes/{ids['change']}/export.json", "/api/me", f"/api/w/{a.wid}/presenter/briefings"):
        assert client.get(path).status_code == 401
    assert client.get(f"/api/w/{a.wid}/changes", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_sales_role_sees_only_approved_language(two_tenants, register):
    a, _, ids = two_tenants
    rep = register("rep")
    a.ok(a.post("/members", {"email": rep.me["user"]["email"], "role": "sales"}))
    for path in ("/overview", "/changes", f"/changes/{ids['change']}", "/deals", "/cards", "/sources", "/runs", "/history", "/approvals",
                 f"/changes/{ids['change']}/export.json", f"/changes/{ids['change']}/export.csv", f"/runs/{ids['run']}/trace", "/metrics", "/actions"):
        assert rep.get(path, wid=a.wid).status_code == 403, path
    assert rep.post("/ask", {"question": "Which deals depend on the new Team price?"}, wid=a.wid).status_code == 403
    assert rep.post(f"/approvals/{ids['approval']}/decide", {"decision": "approve"}, wid=a.wid).status_code == 403
    body = rep.ok(rep.get("/presenter/briefings", wid=a.wid))
    # random hex ids can contain any digit run, so the leak check looks at everything except the id field
    text = json.dumps([{k: v for k, v in b.items() if k != "id"} for b in body["briefings"]])
    assert len(body["briefings"]) == 1
    assert set(body["briefings"][0]) == {"id", "title", "competitor", "plan", "statements", "approved_at", "expires_at"}
    # redaction happens at the API boundary: no deal ids, names, values, exposure, owners or internal notes
    for secret in ("T01", "T02", "T03", "Deal 1", "4000", "6000", "10000", "exposure", "internal", "owner", "skeptic", "input_hash"):
        assert secret not in text, secret
    md = rep.get(f"/presenter/briefings/{ids['briefing']}/export.md", wid=a.wid)
    assert md.status_code == 200 and "Acme Rival" in md.text and "10000" not in md.text and "T01" not in md.text
    assert all(s["sources"] and s["sources"][0][1] for s in body["briefings"][0]["statements"])  # source dates are present


def test_role_matrix_for_internal_roles(two_tenants, register):
    a, _, ids = two_tenants
    analyst, reviewer = register("ana"), register("rev")
    a.ok(a.post("/members", {"email": analyst.me["user"]["email"], "role": "analyst"}))
    a.ok(a.post("/members", {"email": reviewer.me["user"]["email"], "role": "reviewer"}))
    assert reviewer.get("/changes", wid=a.wid).status_code == 200
    assert reviewer.post(f"/sources/{ids['source']}/retract", {"reason": "nope"}, wid=a.wid).status_code == 403
    assert reviewer.patch(f"/deals/{ids['deal']}", {"amount": "1"}, wid=a.wid).status_code == 403
    assert reviewer.post("/runs", {"source_id": ids["source"]}, wid=a.wid).status_code == 403
    assert analyst.patch("/settings", {"mode": "bounded"}, wid=a.wid).status_code == 403
    assert analyst.get("/members", wid=a.wid).status_code == 403
    assert analyst.post("/demo/reset", wid=a.wid).status_code == 403
    assert analyst.post(f"/approvals/{ids['approval']}/decide", {"decision": "approve"}, wid=a.wid).status_code == 403
    assert a.post("/demo/reset").status_code == 403  # admin, but not a demo workspace


def test_demo_workspaces_are_isolated_from_each_other(client):
    from conftest import Api

    one = Api(client, *(lambda j: (j["token"], j))(client.post("/api/demo/session").json()))
    two = Api(client, *(lambda j: (j["token"], j))(client.post("/api/demo/session").json()))
    assert one.wid != two.wid
    src = one.ok(one.get("/sources"))[0]
    assert two.get(f"/sources/{src['id']}").status_code == 404
    assert two.get("/sources", wid=one.wid).status_code == 404
    assert two.post("/api/workspaces", {"name": "x"}).status_code == 403


def test_expired_session_is_rejected(register, monkeypatch):
    api = register("a")
    from datetime import timedelta

    from prism import clock, security

    real = clock.now()
    monkeypatch.setattr(security, "now", lambda: real + timedelta(hours=73))
    assert api.get("/api/me").status_code == 401


def test_login_and_logout(client, register):
    from conftest import PASSWORD

    api = register("carol")
    email = api.me["user"]["email"]
    assert client.post("/api/auth/login", json={"email": email, "password": "wrong-password-123"}).status_code == 401
    tok = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get("/api/me", headers=h).status_code == 200
    assert client.post("/api/auth/logout", headers=h).status_code == 204
    assert client.get("/api/me", headers=h).status_code == 401
    assert client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "display_name": "x", "workspace_name": "y"}).status_code == 409
