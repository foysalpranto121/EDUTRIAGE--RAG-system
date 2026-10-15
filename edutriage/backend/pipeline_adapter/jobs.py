"""
Huey configuration and task definitions (plan §7.4).

One thread, one GPU.  Question jobs get HIGH priority; experiment batches get NORMAL.
All persistent data goes to PostgreSQL; only the job queue messages live in the
SQLite file at data/huey_queue.db.

Usage:
    # From manage.py
    python manage.py run_huey --workers 1

The Huey instance is configured in settings (HUEY dict) and imported here.
"""

from __future__ import annotations

import logging
import time

from django.conf import settings
from django.utils import timezone as dj_timezone

logger = logging.getLogger(__name__)


def _get_huey():
    """Import huey lazily so this module can be imported in tests without huey installed."""
    from huey.contrib.djhuey import HUEY as huey

    return huey


# ---------------------------------------------------------------------------
# Answer-question job
# ---------------------------------------------------------------------------


def enqueue_question_job(run_id: str) -> None:
    """Enqueue a high-priority job to run the pipeline for the given PipelineRun UUID."""
    _run_question_job(str(run_id), priority=10)


def _run_question_job(run_id_str: str, priority: int = 10) -> None:
    """
    The actual Huey task.  Separated so it is easy to call directly in tests
    (with Huey in immediate mode) or to schedule with priority.
    """
    huey = _get_huey()

    @huey.task(priority=priority, context=True)
    def _task(run_id: str):
        _execute_question(run_id)

    _task(run_id_str)


def _execute_question(run_id: str) -> None:
    """
    Worker-side logic: load the run, call the pipeline, persist the response.
    Called inside the Huey worker thread.
    """
    from edutriage_core.contract.schemas import (
        PipelineInput,
        PipelineScope,
        PipelineSystem,
    )

    from apps.tutor.models import Citation, PipelineRun, Response
    from pipeline_adapter.registry import get as get_pipeline
    from pipeline_adapter.trace_sink import django_trace_sink

    start = time.time()
    run = None
    try:
        run = PipelineRun.objects.select_related("question__conversation__textbook").get(pk=run_id)
        if run.status == PipelineRun.Status.CANCELLED:
            return

        run.status = PipelineRun.Status.RUNNING
        run.started_at = dj_timezone.now()
        run.save(update_fields=["status", "started_at"])

        # Build the pipeline input
        conversation = run.question.conversation
        pipeline_fn = get_pipeline(run.system_key)

        pipeline_input = PipelineInput(
            run_id=run_id,
            question=run.question.text,
            scope=PipelineScope(
                textbook_id=conversation.textbook_id,
                max_chapter=conversation.scope_max_chapter.number,
            ),
            system=PipelineSystem(key=run.system_key),
            corpus_version_id=run.corpus_version_id,
        )

        fast_mode = getattr(settings, "HUEY_FAST_MOCK", False)
        output = pipeline_fn(pipeline_input, django_trace_sink, fast=fast_mode)

        end = time.time()
        elapsed_ms = int((end - start) * 1000)

        # If the output has an error, mark the run failed
        if output.error:
            run.status = PipelineRun.Status.FAILED
            run.finished_at = dj_timezone.now()
            run.latency_ms = elapsed_ms
            run.error_code = output.error.get("code", "unknown")
            run.error_message = output.error.get("message", "")
            run.save(update_fields=["status", "finished_at", "latency_ms", "error_code", "error_message"])
            return

        # Update cost stats
        cost = output.cost
        run.llm_calls = cost.llm_calls
        run.tokens_in = cost.tokens_in
        run.tokens_out = cost.tokens_out
        run.peak_vram_mb = cost.peak_vram_mb
        run.latency_ms = elapsed_ms
        run.status = PipelineRun.Status.SUCCEEDED
        run.finished_at = dj_timezone.now()
        run.save(
            update_fields=[
                "status",
                "finished_at",
                "latency_ms",
                "llm_calls",
                "tokens_in",
                "tokens_out",
                "peak_vram_mb",
            ]
        )

        # Persist the response
        nearest_lesson_id = None
        if output.deferral and output.deferral.nearest_lesson_id:
            nearest_lesson_id = output.deferral.nearest_lesson_id

        premise_citation = None
        if output.premise and output.premise.citation:
            from dataclasses import asdict

            premise_citation = asdict(output.premise.citation)

        response = Response.objects.create(
            run=run,
            outcome=output.outcome,
            short_answer=output.short_answer,
            explanation=[
                {
                    "text": s.text,
                    "citations": [
                        {
                            "chunk_id": c.chunk_id,
                            "support_score": c.support_score,
                            "label": c.label,
                        }
                        for c in s.citations
                    ],
                }
                for s in output.explanation
            ],
            premise_statement=output.premise.statement if output.premise else "",
            premise_correction=output.premise.correction if output.premise else "",
            premise_citation=premise_citation,
            deferral_reason=output.deferral.reason if output.deferral else "",
            deferral_message=output.deferral.message if output.deferral else "",
            nearest_lesson_id=nearest_lesson_id,
            reliability_score=output.reliability_score,
            gate_threshold=output.gate_threshold,
            released=output.released,
            failure_type=output.failure_type or "",
        )

        # Persist citations (sentence-level)
        for s_idx, sentence in enumerate(output.explanation):
            for cit in sentence.citations:
                try:
                    Citation.objects.create(
                        response=response,
                        sentence_index=s_idx,
                        chunk_id=cit.chunk_id,
                        support_score=cit.support_score,
                        label=cit.label,
                    )
                except Exception:
                    # chunk_id may not exist in the DB yet (Phase 3 mock uses dummy IDs)
                    logger.warning(
                        "_execute_question: skipping citation for chunk_id=%s (not in DB)", cit.chunk_id
                    )

        # Update conversation's updated_at
        conversation.save(update_fields=["updated_at"])

    except PipelineRun.DoesNotExist:
        logger.error("_execute_question: PipelineRun %s not found", run_id)
    except Exception:
        logger.exception("_execute_question: unexpected error for run %s", run_id)
        if run is not None:
            run.status = PipelineRun.Status.FAILED
            run.finished_at = dj_timezone.now()
            run.latency_ms = int((time.time() - start) * 1000)
            run.error_code = "internal_error"
            run.error_message = "An unexpected error occurred in the pipeline worker."
            run.save(update_fields=["status", "finished_at", "latency_ms", "error_code", "error_message"])
