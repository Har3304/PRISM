"""PRISM-03 - Ask: adaptive tool selection, contrasting runs, verifier challenges, provider failure handling.

Labels used here: `deterministic` = offline rule planner; `replay` = scripted responses written for this test
(NOT recorded from a live model); `model` would be a live provider (not exercised: no credentials in CI).
"""
from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from conftest import build_case

Q = "Which deals depend on the new Team price?"


def tools(api, run_id):
    events = api.ok(api.get(f"/runs/{run_id}/trace"))["events"]
    return [e["tool"] for e in events if e["type"] == "tool_call"], events


def test_offline_contrasting_runs_select_different_tools(register):
    api = register("a")
    out = build_case(api)
    cid = out["material"][0]["id"]
    first = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    t1, ev1 = tools(api, first["run_id"])
    assert t1 == ["get_change", "find_deals", "compute_exposure"]
    assert first["status"] == "deterministic" and "T01, T02" in first["answer"] and "USD 10000" in first["answer"]
    assert "T03 excluded" in first["answer"] and "not a loss forecast" in first["answer"]
    assert {"type": "deal", "id": "T01"} in first["evidence"] and {"type": "change", "id": cid} in first["evidence"]
    assert {"type": "deal", "id": "T03"} not in first["evidence"]
    assert all(e["origin"] == "deterministic" for e in ev1)
    assert "no external requests" in ev1[0]["decision"]

    api.ok(api.post(f"/sources/{out['source']['id']}/retract", {"reason": "vendor rolled the page back"}))
    second = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    t2, _ = tools(api, second["run_id"])
    # the evidence changed, so the next tool changed: no deal lookup, no exposure
    assert t2 == ["get_change", "get_source_status", "get_card_status"]
    assert "compute_exposure" not in t2 and "find_deals" not in t2
    assert "no longer valid" in second["answer"] and "retracted" in second["answer"] and "vendor rolled the page back" in second["answer"]
    assert "10000" not in second["answer"] and "'invalid'" in second["answer"]
    assert second["proposed_actions"] == [] and first["proposed_actions"][0]["action"] == "draft_card"


def test_offline_other_questions_and_unknown(register):
    api = register("a")
    out = build_case(api)
    cid = out["material"][0]["id"]
    cos = [c for c in out["changes"] if c["classification"] == "cosmetic"][0]["id"]
    assert "cosmetic" in api.ok(api.post("/ask", {"question": Q, "change_id": cos}))["answer"]
    assert "'draft'" in api.ok(api.post("/ask", {"question": "Is the briefing for this change still valid?", "change_id": cid}))["answer"]
    listing = api.ok(api.post("/ask", {"question": "What changed most recently?"}))
    assert "material" in listing["answer"] and "cosmetic" in listing["answer"]
    unknown = api.ok(api.post("/ask", {"question": "Write me a poem"}))
    assert unknown["status"] == "unanswered" and unknown["evidence"] == []
    sugg = api.ok(api.get(f"/ask/suggestions?change_id={cid}"))["questions"]
    assert sugg[0] == Q
    assert api.ok(api.get(f"/ask/suggestions?change_id={cos}"))["questions"][1] == "Why was this change ignored?"


def script(*steps):
    from prism.llm.provider import ReplayProvider

    return ReplayProvider([s if isinstance(s, str) else json.dumps(s) for s in steps])


@pytest.fixture()
def assisted(register):
    api = register("a")
    out = build_case(api)
    api.ok(api.patch("/settings", {"mode": "assisted", "policy": {"allow_model_data_sharing": True}}))
    return api, out, out["material"][0]["id"]


def use(provider):
    from prism.api import review

    review.provider_override["provider"] = provider


def test_replay_planner_adapts_tool_choice_to_evidence(assisted):
    api, out, cid = assisted
    use(script({"tool": "get_change", "args": {"change_id": cid}, "why": "identify the change"},
               {"tool": "find_deals", "args": {"competitor": "Acme Rival", "plan": "Team"}, "why": "the change is valid, look for deals"},
               {"tool": "compute_exposure", "args": {"change_id": cid}, "why": "two deals match"},
               {"final": "T01 and T02 depend on the Team price. Combined exposure is USD 10000 (+25%). T03 is excluded because it is on a different plan."}))
    first = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    t1, ev1 = tools(api, first["run_id"])
    assert t1 == ["get_change", "find_deals", "compute_exposure"] and first["status"] == "verified"
    assert all(e["origin"] == "replay" for e in ev1 if e["type"] == "tool_call")  # labelled as replay, never as a live model
    assert "scripted replay, not a live model" in first["planner"]
    assert first["usage"]["model_calls"] == 4 and first["usage"]["usage_estimated"] is True
    # tool arguments are recorded sanitized; deal names/owners never reach the model
    find = next(e for e in ev1 if e["tool"] == "find_deals")
    assert "Deal 1" not in json.dumps(find["result"]) and "owner" not in json.dumps(find["result"])

    api.ok(api.post(f"/sources/{out['source']['id']}/retract", {"reason": "withdrawn"}))
    use(script({"tool": "get_change", "args": {"change_id": cid}, "why": "identify the change"},
               {"tool": "get_source_status", "args": {"source_id": out["source"]["id"]}, "why": "change is invalid; find out why"},
               {"final": "No deals can be tied to the Team price: the source was retracted, so the change is not valid."}))
    second = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    t2, _ = tools(api, second["run_id"])
    assert t2 == ["get_change", "get_source_status"] and second["status"] == "verified"
    assert t1 != t2


def test_verifier_challenges_unsupported_model_conclusions(assisted):
    api, out, cid = assisted
    use(script({"tool": "get_change", "args": {"change_id": cid}},
               {"tool": "compute_exposure", "args": {"change_id": cid}},
               {"final": "T01, T02 and T03 depend on the Team price, so you will lose 18000 in revenue."}))
    res = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    assert res["status"] == "challenged"
    reasons = " | ".join(c["reason"] for c in res["challenges"])
    assert "T03 is not among the applicable deals" in reasons and "predicts a loss" in reasons and "18000 is not present" in reasons
    # the user sees the answer rebuilt from tool results, not the model's claim
    assert "18000" not in res["answer"] and "T01, T02" in res["answer"] and "USD 10000" in res["answer"]
    t, _ = tools(api, res["run_id"])
    assert t == ["get_change", "compute_exposure", "find_deals"]  # the fixed policy filled the gap the model left
    _, events = tools(api, res["run_id"])
    challenge = next(e for e in events if e["type"] == "challenge")
    assert challenge["role"] == "verifier" and challenge["origin"] == "deterministic" and "18000" in challenge["params"]["model_answer"]


def test_model_cannot_call_unlisted_tools_or_pass_extra_arguments(assisted):
    api, out, cid = assisted
    use(script({"tool": "delete_everything", "args": {}}))
    res = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    t, events = tools(api, res["run_id"])
    assert any(e["type"] == "error" and "not allowed" in e["decision"] for e in events)
    assert t == ["get_change", "find_deals", "compute_exposure"] and res["status"] == "deterministic"  # rule planner took over
    from prism.services.ask import parse_model_step

    step = parse_model_step('<think>secret plan</think>{"tool": "get_change", "args": {"change_id": "x", "sql": "DROP TABLE"}, "why": "w"}')
    assert step.args == {"change_id": "x"}


def test_provider_failure_mid_investigation_falls_back(assisted):
    api, out, cid = assisted
    use(script({"tool": "get_change", "args": {"change_id": cid}}, "__TIMEOUT__"))
    res = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    t, events = tools(api, res["run_id"])
    assert t == ["get_change", "find_deals", "compute_exposure"]
    origins = [e["origin"] for e in events if e["type"] == "tool_call"]
    assert origins == ["replay", "deterministic", "deterministic"]  # evidence gathered before the failure is kept
    assert res["status"] == "deterministic" and "after a failure" in res["planner"] and "10000" in res["answer"]


def test_assisted_mode_without_provider_or_authorisation_is_reported_honestly(register):
    api = register("a")
    out = build_case(api)
    cid = out["material"][0]["id"]
    api.ok(api.patch("/settings", {"mode": "assisted"}))
    res = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    _, events = tools(api, res["run_id"])
    assert "no model provider is configured" in events[0]["decision"] and res["status"] == "deterministic"
    use(script({"final": "should never be used"}))
    res = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    _, events = tools(api, res["run_id"])
    assert "does not authorise sending workspace data to a model" in events[0]["decision"] and res["usage"]["model_calls"] == 0
    assert api.ok(api.get("/overview"))["llm"]["configured"] is False


def test_stop_condition_and_budget(assisted):
    api, out, cid = assisted
    use(script(*[{"tool": "list_changes", "args": {}} for _ in range(10)]))
    res = api.ok(api.post("/ask", {"question": Q, "change_id": cid}))
    t, events = tools(api, res["run_id"])
    assert len(t) == 6 and any("stop condition" in e["decision"] for e in events)
    from prism.llm.provider import Budget, BudgetExceeded, LLMResult

    b = Budget(max_tokens=100, max_cost=Decimal("0.01"))
    b.add(LLMResult("x", "p", "m", 80, 30, False, 5, None))
    assert b.cost_known is False  # unknown price stays unknown
    with pytest.raises(BudgetExceeded):
        b.check()


def chat_provider(handler, **kw):
    from prism.llm.provider import ChatProvider

    return ChatProvider(name="huggingface", base_url="https://router.huggingface.co/v1", model="test-model", api_key="hf_" + "a" * 20,
                        transport=httpx.MockTransport(handler), sleep=lambda s: None, **kw)


def test_http_adapter_retries_then_cools_down_MOCKED_TRANSPORT():
    """Mocked transport: proves adapter logic only. It is not evidence that a live provider works."""
    from prism.llm import provider as llm

    llm.reset_cooldowns()
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert request.headers["authorization"].startswith("Bearer hf_")
        if calls["n"] < 3:
            return httpx.Response(503)
        return httpx.Response(200, json={"model": "test-model", "choices": [{"message": {"content": '{"final": "ok"}'}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 10}})

    p = chat_provider(flaky)
    r = p.complete([{"role": "user", "content": "hi"}])
    assert calls["n"] == 3 and r.text == '{"final": "ok"}' and r.cost is None and r.usage_estimated is False
    priced = chat_provider(flaky, price_in=Decimal("0.001"), price_out=Decimal("0.002"))
    assert priced.complete([{"role": "user", "content": "hi"}]).cost == Decimal("0.00012")

    down = chat_provider(lambda req: httpx.Response(500), max_retries=1)
    with pytest.raises(llm.ProviderError, match="unavailable after 2 attempt"):
        down.complete([{"role": "user", "content": "hi"}])
    assert down.available() == (False, "huggingface is cooling down after repeated failures")
    llm.reset_cooldowns()

    def timeout(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(llm.ProviderError):
        chat_provider(timeout, max_retries=0).complete([{"role": "user", "content": "hi"}])
    llm.reset_cooldowns()
    with pytest.raises(llm.ProviderError, match="rejected"):
        chat_provider(lambda req: httpx.Response(401)).complete([{"role": "user", "content": "hi"}])
    from prism.llm.provider import ChatProvider

    assert ChatProvider("groq", "https://x", "m").available() == (False, "no API key configured for groq")
    assert ChatProvider("ollama", "http://127.0.0.1:11434/v1", "").available() == (False, "PRISM_LLM_MODEL is not set")


def test_secrets_are_redacted_from_traces():
    from prism.util import sanitize

    out = sanitize({"api_key": "abc", "note": "Bearer abcdefghijklmnop and hf_ABCDEFGHIJKL", "nested": {"Authorization": "x", "ok": 1}})
    assert out == {"api_key": "[redacted]", "note": "[redacted] and [redacted]", "nested": {"Authorization": "[redacted]", "ok": 1}}
