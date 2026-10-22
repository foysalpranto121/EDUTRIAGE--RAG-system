"""What the queue is doing right now.

The health page shows the job that is running and the jobs that are waiting.
The information comes from PostgreSQL (the queue messages themselves live in
Huey's SQLite file), so it works even when the worker is not running.
"""

from __future__ import annotations

from apps.curriculum.models import CorpusVersion, IngestionJob
from apps.research.models import Experiment
from apps.tutor.models import PipelineRun

MAX_WAITING = 20


def _job(job_id: str, kind: str, label: str, enqueued_at, priority: str = "normal") -> dict:
    return {
        "id": str(job_id),
        "kind": kind,
        "label": label,
        "enqueued_at": enqueued_at,
        "priority": priority,
    }


def queue_status() -> dict:
    """The running job and the waiting jobs."""
    running = None
    waiting: list[dict] = []

    # The health page polls every 5 s: read the question text with the run, and leave the
    # ~10 KB runtime provenance of each run on disk.
    runs = PipelineRun.objects.select_related("question").defer("runtime_provenance")
    run = runs.filter(status=PipelineRun.Status.RUNNING).order_by("queued_at").first()
    if run is not None:
        kind = "question" if run.question_id else "experiment_batch"
        label = (run.question.text if run.question_id else run.system_name) or "Pipeline run"
        running = _job(run.id, kind, label[:120], run.queued_at, "high")

    experiment = Experiment.objects.filter(status=Experiment.Status.RUNNING).order_by("created_at").first()
    if running is None and experiment is not None:
        running = _job(experiment.id, "experiment_batch", experiment.name, experiment.created_at)

    for queued_run in runs.filter(status=PipelineRun.Status.QUEUED).order_by("queued_at")[:MAX_WAITING]:
        kind = "question" if queued_run.question_id else "experiment_batch"
        label = (
            queued_run.question.text if queued_run.question_id else queued_run.system_name
        ) or "Pipeline run"
        waiting.append(_job(queued_run.id, kind, label[:120], queued_run.queued_at, "high"))

    for queued_experiment in (
        Experiment.objects.filter(status__in=[Experiment.Status.QUEUED, Experiment.Status.RUNNING])
        .exclude(status=Experiment.Status.RUNNING)
        .order_by("created_at")[:MAX_WAITING]
    ):
        waiting.append(
            _job(
                queued_experiment.id, "experiment_batch", queued_experiment.name, queued_experiment.created_at
            )
        )

    for job in IngestionJob.objects.filter(status=IngestionJob.Status.QUEUED).order_by("created_at")[
        :MAX_WAITING
    ]:
        waiting.append(_job(job.id, "ingestion", f"Ingest {job.textbook_id}", job.created_at))

    for corpus in CorpusVersion.objects.filter(status=CorpusVersion.Status.BUILDING).order_by("created_at")[
        :MAX_WAITING
    ]:
        waiting.append(_job(corpus.id, "index_build", f"Index {corpus.name}", corpus.created_at))

    return {"running": running, "waiting": waiting}
