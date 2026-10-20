"""Worker heartbeat helpers.

The worker process refreshes a single ``WorkerState`` row; the health endpoint
reads it.  A heartbeat older than ``OFFLINE_AFTER_SECONDS`` means the worker is
gone (plan §7.4).
"""

from __future__ import annotations

import logging
import threading
import time

from django.db import close_old_connections
from django.utils import timezone

from .models import WorkerState

logger = logging.getLogger(__name__)

WORKER_NAME = "worker"
HEARTBEAT_INTERVAL_SECONDS = 10
OFFLINE_AFTER_SECONDS = 30

_thread: threading.Thread | None = None


def beat(kind: str = "", label: str = "") -> None:
    """Record that the worker is alive, and what it is doing right now."""
    try:
        state, _ = WorkerState.objects.get_or_create(name=WORKER_NAME)
        state.heartbeat_at = timezone.now()
        if kind:
            state.current_job_kind = kind
        if label:
            state.current_job_label = label
        state.save(update_fields=["heartbeat_at", "current_job_kind", "current_job_label", "updated_at"])
    except Exception:
        logger.exception("Could not write the worker heartbeat")


def _heartbeat_loop(interval: int) -> None:
    while True:
        try:
            beat()
        except Exception:
            logger.exception("Heartbeat failed")
        finally:
            close_old_connections()
        time.sleep(interval)


def start_heartbeat_thread(interval: int = HEARTBEAT_INTERVAL_SECONDS) -> threading.Thread:
    """Start the background thread that keeps the heartbeat fresh."""
    global _thread
    if _thread is not None and _thread.is_alive():
        return _thread
    _thread = threading.Thread(target=_heartbeat_loop, args=(interval,), name="edutriage-heartbeat")
    _thread.daemon = True
    _thread.start()
    return _thread


def worker_status() -> dict:
    """The worker part of the health payload (frontend type SystemHealth)."""
    state = WorkerState.objects.filter(name=WORKER_NAME).first()
    if state is None or state.heartbeat_at is None:
        return {"status": "offline", "last_heartbeat": None, "concurrency": 1}
    age = (timezone.now() - state.heartbeat_at).total_seconds()
    if age > OFFLINE_AFTER_SECONDS:
        return {"status": "offline", "last_heartbeat": state.heartbeat_at, "concurrency": 1}
    return {"status": "online", "last_heartbeat": state.heartbeat_at, "concurrency": 1}
