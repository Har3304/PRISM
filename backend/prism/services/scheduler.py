from __future__ import annotations

import logging
import threading

from sqlalchemy import select

from ..db import new_session
from ..models import Workspace
from . import cards as cards_svc
from . import fetcher

log = logging.getLogger("prism.scheduler")
_stop = threading.Event()
_thread: threading.Thread | None = None


def _loop(interval_s: float) -> None:
    while not _stop.wait(interval_s):
        db = new_session()
        try:
            for ws in db.scalars(select(Workspace)):
                cards_svc.expire_due(db, ws.id)  # outdated messaging expires without anyone opening the app
            db.commit()
            fetcher.tick(db)
        except Exception:  # noqa: BLE001 - the scheduler must survive a bad pass
            log.exception("scheduler pass failed")
            db.rollback()
        finally:
            db.close()


def start(interval_s: float = 60) -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(interval_s,), name="prism-scheduler", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
