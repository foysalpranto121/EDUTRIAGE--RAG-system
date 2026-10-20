"""
Huey configuration and task definitions (plan §7.4).

One thread, one GPU.  A student question has a higher priority than an
experiment batch, so an interactive question never waits behind a long run.
All persistent data goes to PostgreSQL; only the job queue messages live in
the SQLite file at data/huey_queue.db.

Usage:
    python manage.py run_huey --workers 1
"""

from __future__ import annotations

import logging
import time

from django.conf import settings
from django.utils import timezone as dj_timezone
from huey.contrib.djhuey import task

logger = logging.getLogger(__name__)

# Huey processes the highest priority first (SqliteHuey orders the task table
# by "priority desc, id asc").
QUESTION_PRIORITY = 100
EXPERIMENT_PRIORITY = 10


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------


@task(priority=QUESTION_PRIORITY)
def run_question_job(run_id: str) -> None:
    """Answer one student question."""
    _execute_question(run_id)


@task(priority=EXPERIMENT_PRIORITY)
def run_experiment_job(experiment_id: str) -> None:
    """Run one experiment batch."""
    from pipeline_adapter.experiment_runner import run_experiment

    run_experiment(experiment_id)


def enqueue_question_job(run_id: str) -> None:
    """Enqueue a job to run the pipeline for the given PipelineRun UUID."""
    run_question_job(str(run_id))


def enqueue_experiment_job(experiment_id: str) -> None:
    """Enqueue the experiment runner for the given Experiment UUID."""
    run_experiment_job(str(experiment_id))


# ---------------------------------------------------------------------------
# Worker-side logic: answer a question
# ---------------------------------------------------------------------------


def _execute_question(run_id: str) -> None:
    """
    Worker-side logic: load the run, call the pipeline, persist the response.
    Called inside the Huey worker thread.
    """
    from apps.system.heartbeat import beat
    from apps.tutor.models import PipelineRun
    from pipeline_adapter.context import build_pipeline_input
    from pipeline_adapter.persistence import persist_output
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

        conversation = run.question.conversation
        beat("question", (run.question.text or "")[:80])

        pipeline_fn = get_pipeline(run.system_key)
        pipeline_input = build_pipeline_input(
            run_id=run_id,
            question=run.question.text,
            textbook=conversation.textbook,
            max_chapter=conversation.scope_max_chapter.number,
            system_key=run.system_key,
            corpus_version_id=run.corpus_version_id,
        )

        fast_mode = getattr(settings, "HUEY_FAST_MOCK", False)
        output = pipeline_fn(pipeline_input, django_trace_sink, fast=fast_mode)

        end = time.time()
        elapsed_ms = int((end - start) * 1000)

        persist_output(run, output, elapsed_ms)
        run.finished_at = dj_timezone.now()
        run.save(update_fields=["finished_at"])

        # Update conversation's updated_at
        conversation.save(update_fields=["updated_at"])

    except PipelineRun.DoesNotExist:
        logger.error("_execute_question: PipelineRun %s not found", run_id)
    except KeyError as exc:
        # The system key is not served in the current PIPELINE_MODE.
        logger.error("_execute_question: %s", exc)
        if run is not None:
            run.status = PipelineRun.Status.FAILED
            run.finished_at = dj_timezone.now()
            run.latency_ms = int((time.time() - start) * 1000)
            run.error_code = "system_unavailable"
            run.error_message = str(exc.args[0] if exc.args else exc)
            run.save(update_fields=["status", "finished_at", "latency_ms", "error_code", "error_message"])
    except Exception:
        logger.exception("_execute_question: unexpected error for run %s", run_id)
        if run is not None:
            run.status = PipelineRun.Status.FAILED
            run.finished_at = dj_timezone.now()
            run.latency_ms = int((time.time() - start) * 1000)
            run.error_code = "internal_error"
            run.error_message = "An unexpected error occurred in the pipeline worker."
            run.save(update_fields=["status", "finished_at", "latency_ms", "error_code", "error_message"])
    finally:
        from apps.system.heartbeat import beat

        beat()
