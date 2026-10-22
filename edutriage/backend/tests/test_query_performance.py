"""Phase 9 performance: polled endpoints keep a constant number of queries and skip heavy columns."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.curriculum.models import CorpusVersion
from apps.research.models import Experiment, MetricSnapshot
from apps.system.queue import queue_status
from tests.factories import ExperimentFactory, SystemConfigFactory
from tests.test_health import make_run

pytestmark = pytest.mark.django_db


def make_experiments(count: int) -> None:
    system = SystemConfigFactory()
    corpus, _ = CorpusVersion.objects.get_or_create(name="Frozen corpus")
    for _ in range(count):
        experiment = ExperimentFactory(system_config=system, corpus_version=corpus)
        MetricSnapshot.objects.create(experiment=experiment, metrics={"n": 1})
        MetricSnapshot.objects.create(experiment=experiment, metrics={"n": 2})


def queries(callable_) -> CaptureQueriesContext:
    with CaptureQueriesContext(connection) as captured:
        callable_()
    return captured


def test_the_experiment_list_does_not_query_per_experiment(client_for):
    client = client_for("researcher")
    make_experiments(2)
    few = len(queries(lambda: client.get("/api/v1/experiments/")))

    make_experiments(6)
    many = len(queries(lambda: client.get("/api/v1/experiments/")))

    assert many == few


def test_the_experiment_list_shows_the_newest_metrics(client_for):
    make_experiments(1)

    body = client_for("researcher").get("/api/v1/experiments/").json()

    assert body[0]["metrics"] == {"n": 2}
    assert body[0]["corpus_version"] == "Frozen corpus"


def test_the_queue_does_not_query_per_waiting_question():
    make_run("First")
    few = len(queries(queue_status))

    for index in range(5):
        make_run(f"Question {index}")
    many = len(queries(queue_status))

    assert many == few


def test_polling_a_run_never_reads_its_runtime_provenance(client_for):
    run = make_run("Why is the sky blue?")
    run.runtime_provenance = {"configuration_identity": {"large": "x" * 1000}}
    run.save(update_fields=["runtime_provenance"])

    captured = queries(lambda: client_for("researcher").get(f"/api/v1/runs/{run.id}/"))

    run_selects = [q["sql"] for q in captured if 'FROM "tutor_pipelinerun"' in q["sql"]]
    assert run_selects
    assert not any("runtime_provenance" in sql for sql in run_selects)


def test_cancelling_a_run_keeps_its_runtime_provenance(client_for):
    run = make_run("Why is the sky blue?")
    run.runtime_provenance = {"kept": True}
    run.save(update_fields=["runtime_provenance"])

    response = client_for("researcher").post(f"/api/v1/runs/{run.id}/cancel/")

    assert response.status_code in (200, 202)
    run.refresh_from_db()
    assert run.runtime_provenance == {"kept": True}
    assert Experiment.objects.count() == 0
