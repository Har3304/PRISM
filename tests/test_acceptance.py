"""PRISM-01 - the acceptance scenario, driven through the public API.

Expected values come only from spec/ACCEPTANCE_CASE.json (and arithmetic done here). The application never
reads that file: `test_expected_values_are_not_in_runtime` checks it.
"""
from __future__ import annotations

import csv
import io
import json
from decimal import Decimal

from conftest import CASE, ROOT, build_case

EXP = CASE["expected"]


def independent_expectation():
    snaps, deals = CASE["inputs"]["snapshots"], CASE["inputs"]["deals"]
    prices = [Decimal(str(s[1])) for s in snaps]
    material = sum(1 for a, b in zip(prices, prices[1:], strict=False) if a != b)
    growth = (prices[-1] - prices[0]) / prices[0] * 100
    exposure = sum(Decimal(str(v)) for plan, v in deals if plan == CASE["inputs"]["plan"])
    return material, growth, exposure


def test_fixture_file_agrees_with_independent_arithmetic():
    material, growth, exposure = independent_expectation()
    assert material == EXP["material_changes"] and growth == EXP["growth_pct"] and exposure == EXP["exposure"]


def test_footer_then_price_rise(register):
    api = register("analyst")
    out = build_case(api)
    assert out["run"]["status"] == "succeeded"
    # one material change (the price), one cosmetic change (the footer)
    assert len(out["material"]) == EXP["material_changes"]
    cosmetic = [c for c in out["changes"] if c["classification"] == "cosmetic"]
    assert len(cosmetic) == 1 and "boilerplate" in cosmetic[0]["reason"]
    assert "new footer" in cosmetic[0]["after_passage"] and "old footer" in cosmetic[0]["before_passage"]
    detail = api.ok(api.get(f"/changes/{out['material'][0]['id']}"))
    assert detail["kind"] == "price" and detail["plan"] == CASE["inputs"]["plan"]
    assert Decimal(detail["before_fact"]["amount"]) == 20 and Decimal(detail["after_fact"]["amount"]) == 25
    exp = detail["exposure"]
    assert Decimal(exp["growth"]["pct"]) == EXP["growth_pct"]
    assert Decimal(exp["exposure_total"]) == EXP["exposure"]
    assert exp["applicable_count"] == 2
    decisions = {d["external_id"]: (d["decision"], Decimal(d["amount"])) for d in exp["deals"]}
    assert decisions == {"T01": ("include", Decimal(4000)), "T02": ("include", Decimal(6000)), "T03": ("exclude", Decimal(8000))}
    # the unrelated deal is excluded for the stated reason, not silently dropped
    assert "Solo" in next(d["reason"] for d in exp["deals"] if d["external_id"] == "T03")
    # price history shown in the UI comes from stored facts
    assert [Decimal(p["amount"]) for p in detail["price_history"]] == [Decimal(str(s[1])) for s in CASE["inputs"]["snapshots"]]
    assert detail["card"]["status"] == "draft"


def test_retraction_invalidates_card(register):
    api = register("analyst")
    out = build_case(api)
    cid = out["material"][0]["id"]
    r = api.ok(api.post(f"/sources/{out['source']['id']}/retract", {"reason": "vendor withdrew the page"}))
    assert r["invalidated"]["cards"] == 1
    detail = api.ok(api.get(f"/changes/{cid}"))
    assert detail["card"]["status"] == EXP["after_retraction"]
    assert detail["exposure"]["status"] == "invalid" and detail["valid"] is False
    # nothing can be recomputed from retracted evidence
    assert api.post(f"/changes/{cid}/exposure", {}).status_code == 409


def test_same_result_through_export(register):
    api = register("analyst")
    out = build_case(api)
    cid = out["material"][0]["id"]
    bundle = json.loads(api.get(f"/changes/{cid}/export.json").text)
    assert Decimal(bundle["calculated"]["exposure_total"]) == EXP["exposure"]
    assert Decimal(bundle["calculated"]["growth"]["pct"]) == EXP["growth_pct"]
    assert bundle["calculated"]["loss_forecast"] is None
    rows = list(csv.reader(io.StringIO(api.get(f"/changes/{cid}/export.csv").text)))
    included = [r for r in rows[1:] if len(r) > 8 and r[8] == "include"]
    assert sum(Decimal(r[6]) for r in included) == EXP["exposure"]
    assert ["exposure_total", "10000", "USD", "status", "valid"] in rows


def test_demo_workspace_uses_the_same_services(demo):
    """The public demo starts with staged captures and produces its numbers by running the pipeline."""
    assert api_changes(demo) == []  # nothing precomputed
    src = demo.ok(demo.get("/sources"))[0]
    assert src["staged"] == 2
    run = demo.ok(demo.post("/runs", {"source_id": src["id"], "wait": True}))
    assert run["result"]["material_changes"] == EXP["material_changes"] and run["result"]["cosmetic_changes"] == 1
    material = [c for c in api_changes(demo) if c["classification"] == "material"][0]
    assert Decimal(material["exposure"]["exposure_total"]) == EXP["exposure"]
    assert Decimal(material["exposure"]["growth_pct"]) == EXP["growth_pct"]


def api_changes(api):
    return api.ok(api.get("/changes"))


def test_editable_alternative_input_changes_the_result(demo):
    """Not hardcoded: a different price and a different deal value give different, correct numbers."""
    src = demo.ok(demo.get("/sources"))[0]
    demo.ok(demo.post("/runs", {"source_id": src["id"], "wait": True}))
    demo.ok(demo.post("/demo/capture", {"team_price": "31"}))
    demo.ok(demo.post("/runs", {"source_id": src["id"], "wait": True}))
    newest = [c for c in api_changes(demo) if c["classification"] == "material"][0]
    detail = demo.ok(demo.get(f"/changes/{newest['id']}"))
    assert Decimal(detail["exposure"]["growth"]["pct"]) == (Decimal(31) - 25) / 25 * 100  # 24
    d01 = next(d for d in demo.ok(demo.get("/deals")) if d["external_id"] == "D01")
    demo.ok(demo.patch(f"/deals/{d01['id']}", {"amount": "4500"}))
    again = demo.ok(demo.post(f"/changes/{newest['id']}/exposure", {}))
    assert Decimal(again["exposure_total"]) == Decimal(4500) + 6000


def test_fresh_workspace_has_no_sample_records(register):
    api = register("newcustomer")
    assert api.ok(api.get("/sources")) == [] and api.ok(api.get("/deals")) == [] and api.ok(api.get("/changes")) == []


def test_expected_values_are_not_in_runtime():
    """The service must compute, never look up: no runtime module references the acceptance file."""
    for path in (ROOT / "backend").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "ACCEPTANCE_CASE" not in text, path
    for path in (ROOT / "frontend" / "src").rglob("*.ts*"):
        assert "ACCEPTANCE_CASE" not in path.read_text(encoding="utf-8"), path
