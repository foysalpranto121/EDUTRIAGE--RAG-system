"""Phase 9 archive: pre-run backups, per-experiment archives and CSV report tables."""

import csv
import io
import json
import subprocess
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.metrics.metrics import MetricInput
from edutriage_core.research.report import (
    REPORT_TABLE_COLUMNS,
    RunEvidence,
    build_research_report,
    report_tables,
)

from apps.research.exports import RESULT_COLUMNS
from apps.research.models import Experiment, ItemResult, MetricSnapshot
from apps.system import backup
from tests.factories import DatasetFactory, DatasetItemFactory, ExperimentFactory, SystemConfigFactory

# --- pre-run backups ---------------------------------------------------------


@pytest.fixture
def fake_pg_dump(monkeypatch):
    """Record the pg_dump call and write a non-empty dump where it asked."""
    calls = []

    def run(command, **kwargs):
        calls.append({"command": command, "env": kwargs.get("env", {})})
        Path(command[command.index("--file") + 1]).write_bytes(b"PGDMP")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(backup.subprocess, "run", run)
    return calls


def test_a_backup_is_a_custom_format_dump_in_the_pre_run_folder(settings, tmp_path, fake_pg_dump):
    settings.PG_BIN = r"C:\Program Files\PostgreSQL\18\bin"

    target = backup.backup_database("before B3 / test")

    assert target.parent == tmp_path / "backups" / "pre-run"
    assert target.name.endswith("_before-B3-test.dump")
    command = fake_pg_dump[0]["command"]
    assert Path(command[0]).name.startswith("pg_dump")
    assert Path(command[0]).parent == Path(settings.PG_BIN)
    assert "--format=custom" in command
    assert command[-1] == settings.DATABASES["default"]["NAME"]


def test_the_password_goes_through_the_environment_never_the_command_line(
    settings, monkeypatch, fake_pg_dump
):
    monkeypatch.setitem(settings.DATABASES["default"], "PASSWORD", "s3cret-value")

    backup.backup_database("check")

    assert fake_pg_dump[0]["env"]["PGPASSWORD"] == "s3cret-value"
    assert not any("s3cret-value" in part for part in fake_pg_dump[0]["command"])


def test_a_failed_dump_raises_and_leaves_no_partial_file(monkeypatch, tmp_path):
    def run(command, **kwargs):
        Path(command[command.index("--file") + 1]).write_bytes(b"partial")
        return subprocess.CompletedProcess(command, 1, "", "pg_dump: error: connection refused")

    monkeypatch.setattr(backup.subprocess, "run", run)

    with pytest.raises(backup.BackupError, match="connection refused"):
        backup.backup_database("broken")
    assert list((tmp_path / "backups" / "pre-run").iterdir()) == []


def test_a_missing_pg_dump_raises_a_backup_error(monkeypatch):
    def run(command, **kwargs):
        raise FileNotFoundError(command[0])

    monkeypatch.setattr(backup.subprocess, "run", run)

    with pytest.raises(backup.BackupError, match="could not run"):
        backup.backup_database("missing")


@pytest.fixture
def research_run(db, monkeypatch):
    """run_experiment with the runner stubbed out; records the order of backup and run."""
    from apps.research.management.commands import run_experiment as command

    events = []
    monkeypatch.setattr(command, "run_experiment", lambda *args, **kwargs: events.append("run"))
    monkeypatch.setattr(
        command, "backup_database", lambda label: events.append(f"backup:{label}") or Path("x.dump")
    )
    SystemConfigFactory(key="B3", name="B3")
    dataset = DatasetFactory()
    return events, str(dataset.pk)


def test_a_research_run_is_backed_up_before_it_starts(research_run):
    events, dataset = research_run

    call_command(
        "run_experiment", system="B3", dataset=[dataset], research=True, purpose="dev", stdout=io.StringIO()
    )

    assert events == ["backup:before-B3-dev", "run"]
    assert "Pre-run backup: x.dump" in Experiment.objects.get().notes


def test_no_backup_skips_the_backup(research_run):
    events, dataset = research_run

    call_command(
        "run_experiment", system="B3", dataset=[dataset], research=True, no_backup=True, stdout=io.StringIO()
    )

    assert events == ["run"]


def test_a_development_run_is_not_backed_up(research_run):
    events, dataset = research_run

    call_command("run_experiment", system="B3", dataset=[dataset], stdout=io.StringIO())

    assert events == ["run"]


def test_a_failed_backup_refuses_the_research_run_and_creates_nothing(research_run, monkeypatch):
    from apps.research.management.commands import run_experiment as command

    events, dataset = research_run

    def fail(label):
        raise backup.BackupError("pg_dump failed (exit 1): connection refused")

    monkeypatch.setattr(command, "backup_database", fail)

    with pytest.raises(CommandError, match="--no-backup"):
        call_command("run_experiment", system="B3", dataset=[dataset], research=True, stdout=io.StringIO())
    assert events == []
    assert not Experiment.objects.exists()


# --- per-experiment CSV and archive -----------------------------------------


@pytest.fixture
def finished_experiment(db):
    system = SystemConfigFactory(key="B5", name="B5")
    dataset = DatasetFactory(name="EduRel v1 S1 test")
    first = DatasetItemFactory(dataset=dataset, external_id="tqa-1", question="Why do plants need light?")
    second = DatasetItemFactory(dataset=dataset, external_id="tqa-2", question="Why does ice float?")
    experiment = ExperimentFactory(
        system_config=system, status=Experiment.Status.SUCCEEDED, seed=7, items_total=2, items_done=2
    )
    experiment.datasets.set([dataset])
    ItemResult.objects.create(
        experiment=experiment,
        dataset_item=first,
        outcome="answered",
        predicted_answer="For photosynthesis.",
        is_correct=True,
        judge_source="nli",
        judge_label="nli-entailed",
        reliability=0.91,
    )
    ItemResult.objects.create(experiment=experiment, dataset_item=second, outcome="deferred", abstained=True)
    MetricSnapshot.objects.create(
        experiment=experiment,
        metrics={
            "n": 2,
            "accuracy": {"value": 1.0, "ci_low": 1.0, "ci_high": 1.0},
            "provenance": {"research_ready": False, "reasons": ["mock_pipeline"]},
        },
    )
    return experiment


def test_the_csv_export_traces_every_row_to_its_experiment(client_for, finished_experiment):
    response = client_for("researcher").get(f"/api/v1/experiments/{finished_experiment.id}/export/")

    rows = list(csv.DictReader(io.StringIO(response.content.decode())))
    assert list(rows[0]) == RESULT_COLUMNS
    assert {row["experiment_id"] for row in rows} == {str(finished_experiment.id)}
    assert rows[0]["system_key"] == "B5"
    assert rows[0]["seed"] == "7"
    assert rows[0]["slice"] == "S1"
    assert rows[0]["judge_label"] == "nli-entailed"
    assert rows[0]["reliability"] == "0.91"
    assert rows[1]["outcome"] == "deferred"


def test_archive_writes_results_metrics_and_identity(settings, tmp_path, finished_experiment):
    call_command("archive_experiments", stdout=io.StringIO())

    snapshot = finished_experiment.metric_snapshots.get()
    folder = tmp_path / "exports" / "experiments" / str(finished_experiment.id) / f"snapshot-{snapshot.id}"
    rows = list(csv.DictReader((folder / "results.csv").open(encoding="utf-8")))
    assert len(rows) == 2
    metrics = json.loads((folder / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["metrics"]["accuracy"]["value"] == 1.0
    assert metrics["snapshot_id"] == snapshot.id
    assert metrics["evidence_status"] == "development_only"
    assert metrics["evidence_readiness_reasons"] == ["mock_pipeline"]
    identity = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    assert identity["id"] == str(finished_experiment.id)
    assert identity["system"]["key"] == "B5"
    assert identity["seed"] == 7
    assert identity["datasets"][0]["name"] == "EduRel v1 S1 test"


def test_archive_never_rewrites_and_keeps_every_rescoring(settings, tmp_path, finished_experiment):
    call_command("archive_experiments", stdout=io.StringIO())
    output = io.StringIO()
    call_command("archive_experiments", stdout=output)
    assert "Archived 0" in output.getvalue()

    MetricSnapshot.objects.create(experiment=finished_experiment, metrics={"n": 2})
    call_command("archive_experiments", stdout=io.StringIO())

    folders = sorted(
        p.name for p in (tmp_path / "exports" / "experiments" / str(finished_experiment.id)).iterdir()
    )
    assert len(folders) == 2


def test_a_crashed_archive_is_redone_not_mistaken_for_a_finished_one(settings, tmp_path, finished_experiment):
    snapshot = finished_experiment.metric_snapshots.get()
    experiment_folder = tmp_path / "exports" / "experiments" / str(finished_experiment.id)
    leftover = experiment_folder / f"snapshot-{snapshot.id}.partial"
    leftover.mkdir(parents=True)
    (leftover / "results.csv").write_text("half a file", encoding="utf-8")

    call_command("archive_experiments", stdout=io.StringIO())

    assert sorted(p.name for p in experiment_folder.iterdir()) == [f"snapshot-{snapshot.id}"]
    rows = list(
        csv.DictReader((experiment_folder / f"snapshot-{snapshot.id}" / "results.csv").open(encoding="utf-8"))
    )
    assert len(rows) == 2


def test_archive_skips_unfinished_experiments(settings, tmp_path, finished_experiment):
    finished_experiment.status = Experiment.Status.AWAITING_EVALUATION
    finished_experiment.save(update_fields=["status"])

    call_command("archive_experiments", stdout=io.StringIO())

    assert not (tmp_path / "exports" / "experiments").exists()


def test_archive_rejects_an_unknown_experiment(db):
    with pytest.raises(CommandError, match="does not exist"):
        call_command(
            "archive_experiments", experiment=["00000000-0000-0000-0000-000000000000"], stdout=io.StringIO()
        )


# --- research report tables --------------------------------------------------


def evidence(system, seed=42, answers=(True, False)):
    return RunEvidence(
        experiment_id=f"{system}-{seed}",
        system=system,
        seed=seed,
        items={str(i): MetricInput(is_correct=correct) for i, correct in enumerate(answers)},
        judges={str(i): "nli" for i in range(len(answers))},
        provenance={"research_ready": True, "evidence_scope": "test"},
        metrics={
            "n": len(answers),
            "accuracy": {"value": 0.5, "ci_low": 0.0, "ci_high": 1.0},
            "per_slice": [{"slice": "S1", "n": 2, "accuracy": 0.5}],
            "provenance": {"ignored": True},
        },
    )


def test_report_tables_name_the_experiments_behind_every_number():
    report = build_research_report([evidence("B3"), evidence("edutriage")], resamples=10)

    tables = report_tables(report)

    assert set(tables) == set(REPORT_TABLE_COLUMNS)
    for name, rows in tables.items():
        assert all(list(row) == REPORT_TABLE_COLUMNS[name] for row in rows)
    accuracy = [row for row in tables["run_metrics"] if row["metric"] == "accuracy" and not row["slice"]]
    assert {row["experiment_id"] for row in accuracy} == {"B3-42", "edutriage-42"}
    assert accuracy[0]["ci_high"] == 1.0
    assert any(row["slice"] == "S1" and row["metric"] == "accuracy" for row in tables["run_metrics"])
    assert not any(row["metric"] == "provenance" for row in tables["run_metrics"])
    comparison = tables["comparisons"][0]
    assert (comparison["left_experiments"], comparison["right_experiments"]) == ("B3-42", "edutriage-42")
    assert tables["mcnemar"][0]["p_value_holm"] is not None
    assert tables["summary"][0]["runtime_evidence_ready"] is True


def test_report_command_writes_csv_tables_and_never_overwrites(tmp_path, finished_experiment):
    folder = tmp_path / "tables"

    call_command(
        "export_research_report",
        experiment=[str(finished_experiment.pk)],
        resamples=10,
        csv_dir=str(folder),
        stdout=io.StringIO(),
    )

    assert sorted(path.name for path in folder.iterdir()) == sorted(
        f"{name}.csv" for name in REPORT_TABLE_COLUMNS
    )
    rows = list(csv.DictReader((folder / "run_metrics.csv").open(encoding="utf-8")))
    assert {row["experiment_id"] for row in rows} == {str(finished_experiment.pk)}
    with pytest.raises(CommandError, match="never overwritten"):
        call_command(
            "export_research_report",
            experiment=[str(finished_experiment.pk)],
            resamples=10,
            csv_dir=str(folder),
            stdout=io.StringIO(),
        )
