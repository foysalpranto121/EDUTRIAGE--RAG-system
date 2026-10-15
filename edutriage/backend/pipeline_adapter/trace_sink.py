"""
Trace sink: persists TraceStep dataclasses from edutriage_core into the Django
database during a pipeline run (plan §7.4).

Called from the Huey worker thread, so it must be safe to call concurrently with
the API's read queries.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from edutriage_core.contract.schemas import TraceStep as CoreTraceStep

logger = logging.getLogger(__name__)


def _to_dt(unix_ts: float):
    """Convert a Unix timestamp (float) to a timezone-aware datetime."""
    return datetime.fromtimestamp(unix_ts, tz=UTC)


def django_trace_sink(run_id: str, step: CoreTraceStep) -> None:
    """
    Writes one TraceStep row to the database and updates the PipelineRun's
    status to 'running' on the first step.

    This is the TraceSink that the Huey job passes to edutriage_core.
    It is only called from within the worker thread, after Django is set up.
    """
    # Import inside the function so this module can be imported safely in edutriage_core tests
    from apps.tutor.models import PipelineRun
    from apps.tutor.models import TraceStep as DbTraceStep

    try:
        decision_data = None
        if step.decision is not None:
            from dataclasses import asdict

            decision_data = asdict(step.decision)

        DbTraceStep.objects.create(
            run_id=run_id,
            order=step.order,
            stage=step.stage,
            action=step.action or "",
            round=step.round,
            started_at=_to_dt(step.started_at),
            duration_ms=step.duration_ms,
            summary=step.summary,
            signals=step.signals,
            decision=decision_data,
            payload=step.payload,
        )

        # Mark the run as running on the first trace step
        PipelineRun.objects.filter(pk=run_id, status=PipelineRun.Status.QUEUED).update(
            status=PipelineRun.Status.RUNNING
        )
    except Exception:
        logger.exception("django_trace_sink: failed to persist trace step %d for run %s", step.order, run_id)
