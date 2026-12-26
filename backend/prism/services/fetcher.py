"""Scheduled collection of authorised public sources.

Guard rails: disabled in offline mode; host must be on the workspace allowlist; robots.txt is honoured;
a minimum interval per source is enforced; responses are size-limited; private/loopback hosts are refused.
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.robotparser
from collections.abc import Callable
from datetime import timedelta
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import now
from ..config import get_settings
from ..models import RawDocument, Source, Workspace
from ..util import audit
from . import cards as cards_svc
from . import pipeline
from . import runs as runs_svc
from .pipeline import DomainError

USER_AGENT = "PRISM-watcher/0.1 (respects robots.txt)"
Fetch = Callable[[str], tuple[str, str]]  # url -> (content, content_type)


def _public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


def http_fetch(url: str) -> tuple[str, str]:
    parsed = urlparse(url)
    if not _public_host(parsed.hostname or ""):
        raise DomainError("host does not resolve to a public address", 422)
    rp = urllib.robotparser.RobotFileParser()
    limit = get_settings().max_upload_bytes
    with httpx.Client(timeout=15, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as client:
        robots = client.get(f"{parsed.scheme}://{parsed.netloc}/robots.txt")
        rp.parse(robots.text.splitlines() if robots.status_code == 200 else [])
        if not rp.can_fetch(USER_AGENT, url):
            raise DomainError("robots.txt disallows fetching this URL", 403)
        with client.stream("GET", url) as resp:
            if resp.status_code != 200:
                raise DomainError(f"source returned HTTP {resp.status_code}", 502)
            chunks, size = [], 0
            for chunk in resp.iter_bytes():
                size += len(chunk)
                if size > limit:
                    raise DomainError("page is larger than the configured limit", 413)
                chunks.append(chunk)
            ctype = "html" if "html" in resp.headers.get("content-type", "") else "text"
            return b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace"), ctype


def check_allowed(ws: Workspace, source: Source) -> None:
    if ws.mode == "offline":
        raise DomainError("offline mode: PRISM makes no external requests. Upload a capture instead, or switch mode in Settings.", 409)
    if not source.url:
        raise DomainError("this source has no URL; upload captures instead", 422)
    parsed = urlparse(source.url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise DomainError("only https URLs can be fetched", 422)
    pol = cards_svc.policy(ws)
    if parsed.hostname.lower() not in {h.lower() for h in pol["fetch_allow_hosts"]}:
        raise DomainError(f"host '{parsed.hostname}' is not on this workspace's allowlist of authorised sources", 403)
    if source.last_fetched_at and now() - source.last_fetched_at < timedelta(minutes=pol["min_fetch_interval_minutes"]):
        raise DomainError(f"rate limit: this source was fetched less than {pol['min_fetch_interval_minutes']} minutes ago", 429)


def fetch_source(db: Session, ws: Workspace, source: Source, fetch: Fetch = http_fetch) -> RawDocument:
    check_allowed(ws, source)
    assert source.url is not None
    content, ctype = fetch(source.url)
    source.last_fetched_at = now()
    return pipeline.stage_document(db, source, content, ctype, None, origin="fetch")


def tick(db: Session, fetch: Fetch = http_fetch) -> list[str]:
    """One scheduler pass. Offline workspaces are skipped entirely. Returns the ids of runs it started and finished."""
    out: list[str] = []
    for ws in db.scalars(select(Workspace).where(Workspace.mode != "offline")):
        pol = cards_svc.policy(ws)
        for source in db.scalars(select(Source).where(Source.workspace_id == ws.id, Source.status == "active", Source.fetch_interval_minutes.is_not(None))):
            interval = max(source.fetch_interval_minutes or 0, pol["min_fetch_interval_minutes"])
            if source.last_fetched_at and now() - source.last_fetched_at < timedelta(minutes=interval):
                continue
            try:
                doc = fetch_source(db, ws, source, fetch)
            except DomainError as exc:
                audit(db, ws.id, None, "fetch.skipped", f"source:{source.id}", reason=exc.message)
                db.commit()
                continue
            if doc.status == "duplicate":
                db.commit()
                continue
            # assisted: analyse, then only *propose* exposure/card.  bounded: apply allowlisted internal steps.
            allow = set(pol["automation_allowlist"]) & cards_svc.AUTOMATABLE
            through = "card" if "draft_card" in allow or ws.mode == "assisted" else ("exposure" if "compute_exposure" in allow else "analysis")
            run, _ = runs_svc.create(db, ws, None, "process", {"source_id": source.id, "through": through, "trigger": "schedule"}, None)
            db.commit()
            runs_svc.advance(db, run)
            out.append(run.id)
    return out
