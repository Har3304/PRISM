#!/usr/bin/env python3
"""Write docs/api/openapi.json and docs/verification/sample_trace.json by running the app in a temporary database."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["PRISM_DATABASE_URL"] = f"sqlite:///{(Path(tmp) / 'docs.db').as_posix()}"
        os.environ["PRISM_LLM_PROVIDER"] = "none"
        from fastapi.testclient import TestClient

        from prism import db
        from prism.app import create_app

        db.init_engine()
        app = create_app(run_scheduler=False)
        (ROOT / "docs" / "api").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "api" / "openapi.json").write_text(json.dumps(app.openapi(), indent=1), encoding="utf-8")
        with TestClient(app) as c:
            s = c.post("/api/demo/session").json()
            h = {"Authorization": f"Bearer {s['token']}"}
            w = f"/api/w/{s['workspaces'][0]['id']}"
            src = c.get(f"{w}/sources", headers=h).json()[0]
            run = c.post(f"{w}/runs", json={"source_id": src["id"], "wait": True}, headers=h).json()
            cid = next(x["id"] for x in c.get(f"{w}/changes", headers=h).json() if x["classification"] == "material")
            q = {"question": "Which deals depend on the new Team price?", "change_id": cid}
            before = c.post(f"{w}/ask", json=q, headers=h).json()
            c.post(f"{w}/sources/{src['id']}/retract", json={"reason": "vendor withdrew the page"}, headers=h)
            after = c.post(f"{w}/ask", json=q, headers=h).json()
            out = {"note": "Produced by scripts/export_docs.py in offline mode on synthetic demo data. origin=deterministic means no model was involved.",
                   "pipeline_run": c.get(f"{w}/runs/{run['id']}/trace", headers=h).json(),
                   "ask_before_retraction": {"answer": before, "trace": c.get(f"{w}/runs/{before['run_id']}/trace", headers=h).json()},
                   "ask_after_retraction": {"answer": after, "trace": c.get(f"{w}/runs/{after['run_id']}/trace", headers=h).json()}}
        (ROOT / "docs" / "verification" / "sample_trace.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
        db.engine().dispose()
    print("wrote docs/api/openapi.json and docs/verification/sample_trace.json")


if __name__ == "__main__":
    main()
