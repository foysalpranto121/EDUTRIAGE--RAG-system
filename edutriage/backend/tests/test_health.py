"""The health endpoint: the worker heartbeat and the queue."""

import pytest
from django.utils import timezone

from apps.curriculum.models import CorpusVersion, IngestionJob
from apps.research.models import Experiment
from apps.system.heartbeat import OFFLINE_AFTER_SECONDS, beat, worker_status
from apps.system.models import WorkerState
from apps.tutor.models import Conversation, PipelineRun, Question
from tests.factories import (
    DatasetFactory,
    ExperimentFactory,
    SystemConfigFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def make_run(text: str = "Why is the sky blue?", status=PipelineRun.Status.QUEUED) -> PipelineRun:
    from tests.factories import ChapterFactory, TextbookFactory

    student = UserFactory(role="student")
    book = TextbookFactory()
    chapter = ChapterFactory(textbook=book, number=1)
    conversation = Conversation.objects.create(student=student, textbook=book, scope_max_chapter=chapter)
    question = Question.objects.create(conversation=conversation, text=text)
    return PipelineRun.objects.create(
        question=question, system_key="mock", system_name="Mock pipeline", status=status
    )


def test_the_worker_is_offline_without_a_heartbeat():
    status = worker_status()

    assert status["status"] == "offline"
    assert status["last_heartbeat"] is None


def test_a_fresh_heartbeat_means_the_worker_is_online():
    beat("question", "Why is the sky blue?")

    status = worker_status()

    assert status["status"] == "online"
    assert status["last_heartbeat"] is not None


def test_an_old_heartbeat_means_the_worker_is_offline():
    state = WorkerState.objects.create(name="worker")
    state.heartbeat_at = timezone.now() - timezone.timedelta(seconds=OFFLINE_AFTER_SECONDS + 10)
    state.save(update_fields=["heartbeat_at"])

    assert worker_status()["status"] == "offline"


def test_the_heartbeat_records_the_current_job():
    beat("experiment_batch", "Main run")

    state = WorkerState.objects.get(name="worker")

    assert state.current_job_kind == "experiment_batch"
    assert state.current_job_label == "Main run"


def test_the_queue_shows_the_waiting_runs(client_for):
    make_run("First question")
    make_run("Second question")

    client = client_for("researcher")
    body = client.get("/api/v1/system/health/").json()

    assert body["queue"]["running"] is None
    assert len(body["queue"]["waiting"]) == 2
    job = body["queue"]["waiting"][0]
    assert set(job) == {"id", "kind", "label", "enqueued_at", "priority"}
    assert job["kind"] == "question"
    assert job["priority"] == "high"


def test_the_queue_shows_the_running_run(client_for):
    make_run("Running question", status=PipelineRun.Status.RUNNING)

    client = client_for("researcher")
    body = client.get("/api/v1/system/health/").json()

    running = body["queue"]["running"]
    assert running is not None
    assert running["kind"] == "question"
    assert running["label"] == "Running question"
    assert body["queue"]["waiting"] == []


def test_the_queue_shows_a_waiting_experiment(client_for):
    system = SystemConfigFactory(key="mock", name="Mock")
    experiment = ExperimentFactory(name="Batch run", system_config=system)
    experiment.datasets.set([DatasetFactory()])
    experiment.status = Experiment.Status.QUEUED
    experiment.save(update_fields=["status"])

    client = client_for("researcher")
    body = client.get("/api/v1/system/health/").json()

    waiting = body["queue"]["waiting"]
    assert len(waiting) == 1
    assert waiting[0]["kind"] == "experiment_batch"
    assert waiting[0]["label"] == "Batch run"


def test_the_queue_shows_an_ingestion_job(client_for):
    from tests.factories import TextbookFactory

    book = TextbookFactory()
    IngestionJob.objects.create(textbook=book, status=IngestionJob.Status.QUEUED)

    client = client_for("researcher")
    body = client.get("/api/v1/system/health/").json()

    waiting = body["queue"]["waiting"]
    assert len(waiting) == 1
    assert waiting[0]["kind"] == "ingestion"


def test_the_queue_shows_an_index_build(client_for):
    from tests.factories import TextbookFactory

    book = TextbookFactory()
    corpus = CorpusVersion.objects.create(name="Building corpus")
    corpus.textbooks.set([book])
    corpus.status = CorpusVersion.Status.BUILDING
    corpus.save(update_fields=["status"])

    client = client_for("researcher")
    body = client.get("/api/v1/system/health/").json()

    waiting = body["queue"]["waiting"]
    assert len(waiting) == 1
    assert waiting[0]["kind"] == "index_build"


def test_the_health_payload_has_the_frontend_shape(client_for):
    client = client_for("researcher")

    body = client.get("/api/v1/system/health/").json()

    assert set(body) == {"mock", "database", "worker", "llm_server", "gpu", "queue", "performance"}
    assert set(body["performance"]) == {"pilot", "recent_runs"}
    assert set(body["database"]) == {"status", "engine", "latency_ms", "size_mb"}
    assert set(body["worker"]) == {"status", "last_heartbeat", "concurrency"}
    assert set(body["llm_server"]) == {"status", "model", "base_url", "tokens_per_second"}
    assert set(body["queue"]) == {"running", "waiting"}
    assert body["mock"] is False


def test_only_researchers_and_admins_see_the_health(client_for):
    assert client_for("student").get("/api/v1/system/health/").status_code == 403
    assert client_for("researcher").get("/api/v1/system/health/").status_code == 200
