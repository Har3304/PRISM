"""Runs: idempotency, step-through, cancellation, checkpoint/resume, interruption recovery, event stream."""
from __future__ import annotations

import json
import time

from conftest import CASE, build_case, deals_csv, page


def staged(api, n=2):
    src = api.ok(api.post("/sources", {"competitor": "Acme Rival", "name": "p", "kind": "snapshot"}))
    batch = api.ok(api.post("/imports/deals/preview", {"filename": "d.csv", "content": deals_csv(CASE["inputs"]["deals"])}))
    api.ok(api.post(f"/imports/{batch['id']}/commit"))
    for footer, price in CASE["inputs"]["snapshots"][: n + 1]:
        api.ok(api.post(f"/sources/{src['id']}/documents", {"content": page(footer, price), "content_type": "html"}))
    return src


def test_idempotency_key_returns_the_same_run(register):
    api = register("a")
    src = staged(api)
    h = {"Idempotency-Key": "abc-123"}
    first = api.post("/runs", {"source_id": src["id"], "wait": True}, headers=h)
    again = api.post("/runs", {"source_id": src["id"], "wait": True}, headers=h)
    assert first.status_code == 200 and again.status_code == 200
    assert again.json()["id"] == first.json()["id"] and again.json()["idempotent_replay"] is True
    assert len(api.ok(api.get("/runs"))) == 1
    assert len([c for c in api.ok(api.get("/changes")) if c["classification"] == "material"]) == 1  # work was not repeated
    conflict = api.post("/runs", {"source_id": src["id"], "through": "analysis", "wait": True}, headers=h)
    assert conflict.status_code == 409


def test_step_through_checkpoints_each_step(register):
    api = register("a")
    src = staged(api)
    run = api.ok(api.post("/runs", {"source_id": src["id"], "step_mode": True}))
    assert run["status"] == "paused" and run["steps_done"] == 0 and run["steps_total"] == 3 * 4 + 2
    seen = []
    while run["status"] == "paused":
        seen.append(run["next_step"])
        run = api.ok(api.post(f"/runs/{run['id']}/advance", {"steps": 1}))
    assert run["status"] == "succeeded" and run["steps_done"] == run["steps_total"]
    assert seen == ["normalize", "diff", "analyze", "skeptic"] * 3 + ["exposure", "card"]
    trace = api.ok(api.get(f"/runs/{run['id']}/trace"))
    seqs = [e["seq"] for e in trace["events"]]
    assert seqs == list(range(1, len(seqs) + 1))
    roles = {e["role"] for e in trace["events"]}
    assert {"watcher", "analyst", "skeptic", "editor", "system"} <= roles
    for e in trace["events"]:  # trace contract: decision, tool, sanitized params, result, evidence, duration, cost
        assert set(e) == {"seq", "ts", "role", "type", "origin", "tool", "decision", "params", "result", "evidence", "duration_ms", "cost"}
        assert e["origin"] == "deterministic"  # no model was involved, and the trace says so


def test_cancel_keeps_completed_steps_and_stops(register):
    api = register("a")
    src = staged(api)
    run = api.ok(api.post("/runs", {"source_id": src["id"], "step_mode": True}))
    api.ok(api.post(f"/runs/{run['id']}/advance", {"steps": 4}))  # baseline capture fully processed
    cancelled = api.ok(api.post(f"/runs/{run['id']}/cancel"))
    assert cancelled["status"] == "cancelled" and cancelled["steps_done"] == 4
    assert api.post(f"/runs/{run['id']}/advance", {"steps": 1}).status_code == 409
    assert api.post(f"/runs/{run['id']}/cancel").status_code == 409
    detail = api.ok(api.get(f"/sources/{src['id']}"))
    assert [d["status"] for d in detail["documents"]] == ["processed", "staged", "staged"]
    # a new run picks up exactly the remaining captures
    rest = api.ok(api.post("/runs", {"source_id": src["id"], "wait": True}))
    assert rest["status"] == "succeeded" and rest["steps_total"] == 2 * 4 + 2 and rest["result"]["material_changes"] == 1


def test_interrupted_run_resumes_from_checkpoint(register):
    api = register("a")
    src = staged(api)
    run = api.ok(api.post("/runs", {"source_id": src["id"], "step_mode": True}))
    api.ok(api.post(f"/runs/{run['id']}/advance", {"steps": 6}))
    # simulate the process dying mid-run, then starting again
    from prism.db import new_session
    from prism.models import Run
    from prism.services import runs

    db = new_session()
    r = db.get(Run, run["id"])
    r.status = "running"
    db.commit()
    assert runs.recover_interrupted(db) == 1
    db.close()
    state = api.ok(api.get(f"/runs/{run['id']}"))
    assert state["status"] == "interrupted" and state["steps_done"] == 6
    done = api.ok(api.post(f"/runs/{run['id']}/resume"))
    assert done["status"] == "succeeded" and done["result"]["material_changes"] == 1
    events = api.ok(api.get(f"/runs/{run['id']}/trace"))["events"]
    normalizes = [e for e in events if e["tool"] == "normalize"]
    assert len(normalizes) == 3  # completed steps were not executed twice


def test_failed_step_is_recorded_and_retryable(register, monkeypatch):
    api = register("a")
    src = staged(api)
    from prism.services import pipeline

    real = pipeline.analyze_document
    calls = {"n": 0}

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("disk full: /secret/path")
        return real(*a, **kw)

    monkeypatch.setattr(pipeline, "analyze_document", flaky)
    run = api.ok(api.post("/runs", {"source_id": src["id"], "wait": True}))
    assert run["status"] == "failed" and run["steps_done"] == 6
    assert "/secret/path" not in run["error"] and "RuntimeError" in run["error"]  # internals are not leaked
    resumed = api.ok(api.post(f"/runs/{run['id']}/resume"))
    assert resumed["status"] == "succeeded" and resumed["error"] is None and resumed["result"]["material_changes"] == 1


def parse_sse(text):
    out = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if fields:
            out.append(fields)
    return out


def test_event_stream_replays_and_resumes_by_sequence(register):
    api = register("a")
    out = build_case(api)
    rid = out["run"]["id"]
    full = parse_sse(api.get(f"/runs/{rid}/events").text)
    steps = [e for e in full if e["event"] == "step"]
    assert [int(e["id"]) for e in steps] == list(range(1, len(steps) + 1))
    assert full[-1]["event"] == "status" and json.loads(full[-1]["data"])["status"] == "succeeded"
    # reconnect after event 5: nothing is repeated, nothing is skipped
    tail = [e for e in parse_sse(api.get(f"/runs/{rid}/events?after=5").text) if e["event"] == "step"]
    assert [int(e["id"]) for e in tail] == list(range(6, len(steps) + 1))
    via_header = parse_sse(api.c.get(api.url(f"/runs/{rid}/events"), headers={**api.h, "Last-Event-ID": str(len(steps))}).text)
    assert [e["event"] for e in via_header] == ["status"]


def test_background_run_returns_durable_id_immediately(register):
    api = register("a")
    src = staged(api)
    resp = api.post("/runs", {"source_id": src["id"]})
    assert resp.status_code == 202
    rid = resp.json()["id"]
    for _ in range(100):
        state = api.ok(api.get(f"/runs/{rid}"))
        if state["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.05)
    assert state["status"] == "succeeded" and state["result"]["material_changes"] == 1


def test_run_on_retracted_source_is_refused(register):
    api = register("a")
    out = build_case(api)
    api.ok(api.post(f"/sources/{out['source']['id']}/retract", {"reason": "gone"}))
    assert api.post("/runs", {"source_id": out["source"]["id"], "wait": True}).status_code == 409
    assert api.post(f"/sources/{out['source']['id']}/documents", {"content": "Team: $1 per seat per month"}).status_code == 409
