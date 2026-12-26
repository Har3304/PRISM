"""Command line: `python -m prism serve | migrate | demo-check`."""
from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prism")
    sub = parser.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="run the API and the built web app")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    sub.add_parser("migrate", help="apply database migrations")
    sub.add_parser("demo-check", help="run the acceptance scenario offline in a temporary database and print the result")
    args = parser.parse_args(argv)

    from .config import get_settings
    from .db import init_engine, migrate

    if args.cmd == "migrate":
        migrate()
        print("migrations applied")
        return 0
    if args.cmd == "serve":
        import uvicorn

        s = get_settings()
        uvicorn.run("prism.app:create_app", factory=True, host=args.host or s.host, port=args.port or s.port, log_level="info")
        return 0
    if args.cmd == "demo-check":
        import tempfile
        from pathlib import Path

        from .db import new_session
        from .models import Change, User, Workspace
        from .services import cards, demo, exposure, pipeline, runs

        with tempfile.TemporaryDirectory() as tmp:
            init_engine(f"sqlite:///{(Path(tmp) / 'check.db').as_posix()}")
            migrate()
            db = new_session()
            user, ws = User(email="check@demo.invalid", display_name="check", is_demo=True), Workspace(name="check", kind="demo")
            db.add_all([user, ws])
            db.flush()
            src = demo.seed(db, ws, user.id)
            run, _ = runs.create(db, ws, user.id, "process", {"source_id": src.id, "through": "card", "trigger": "manual"}, None)
            db.commit()
            runs.advance(db, run)
            change = db.query(Change).filter_by(workspace_id=ws.id, classification="material").one()
            exp = exposure.latest(db, change.id)
            assert exp is not None
            pipeline.retract_source(db, src, "demo-check retraction")
            cards.revalidate(db, ws.id)
            db.commit()
            from .api.workspace import latest_card

            card = latest_card(db, change.id)
            result = run.result or {}
            print(json.dumps({"run_status": run.status, "material_changes": result.get("material_changes"),
                              "cosmetic_changes": result.get("cosmetic_changes"), "growth_pct": exp.result["growth"]["pct"],
                              "exposure_total": exp.result["exposure_total"], "applicable": exp.result["applicable_count"],
                              "card_after_retraction": card.status if card else None}, indent=2))
            db.close()
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
