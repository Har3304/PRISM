"""FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from . import __version__
from .api import auth, review, workspace
from .config import get_settings
from .db import migrate, new_session
from .services import runs as runs_svc
from .services import scheduler
from .services.pipeline import DomainError

log = logging.getLogger("prism")
MAX_BODY = 2 * 1024 * 1024
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'sha256-PLACEHOLDER'; "
                               "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
}


def create_app(run_scheduler: bool | None = None) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        migrate()
        db = new_session()
        try:
            n = runs_svc.recover_interrupted(db)
            if n:
                log.warning("marked %s run(s) as interrupted after restart", n)
        finally:
            db.close()
        if settings.scheduler if run_scheduler is None else run_scheduler:
            scheduler.start()
        yield
        scheduler.stop()

    app = FastAPI(title="PRISM API", version=__version__, lifespan=lifespan,
                  description="Change-to-deal simulator for competitive intelligence. Exposure is never a loss forecast.")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY:
            return JSONResponse({"detail": "request body too large"}, status_code=413)
        response = await call_next(request)
        csp = _csp(settings)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, csp if k == "Content-Security-Policy" else v)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError):
        return JSONResponse({"detail": exc.message}, status_code=exc.code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        errors = [{"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]} for e in exc.errors()]
        return JSONResponse({"detail": "invalid request", "errors": errors}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception):
        log.exception("unhandled error")  # stack trace stays in the server log; the client gets no internals
        return JSONResponse({"detail": "internal error"}, status_code=500)

    app.include_router(auth.router)
    app.include_router(workspace.router)
    app.include_router(review.router)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    dist = settings.frontend_dist

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "not found")
        if not dist.is_dir():
            return JSONResponse({"detail": "frontend is not built. Run scripts/setup, or use the API at /docs."}, status_code=503)
        target = (dist / path).resolve()
        if path and target.is_file() and dist.resolve() in target.parents:
            return FileResponse(target)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


_csp_cache: dict[str, str] = {}


def _csp(settings) -> str:
    """CSP with the hash of the one inline script (the no-flash theme bootstrap) taken from the built index.html."""
    key = str(settings.frontend_dist)
    if key not in _csp_cache:
        import base64
        import hashlib
        import re

        hashes = []
        index = settings.frontend_dist / "index.html"
        if index.is_file():
            for m in re.finditer(r"<script>(.*?)</script>", index.read_text(encoding="utf-8"), flags=re.S):
                hashes.append("'sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode() + "'")
        _csp_cache[key] = SECURITY_HEADERS["Content-Security-Policy"].replace("'sha256-PLACEHOLDER'", " ".join(hashes)).replace("  ", " ")
    return _csp_cache[key]
