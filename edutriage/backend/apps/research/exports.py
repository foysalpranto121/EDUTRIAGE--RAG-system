"""Per-experiment CSV and archive files (implementation plan, Phase 9).

The CSV is what the experiment page downloads. The archive keeps a copy of
every finished experiment's results, metrics and identity next to the
database backups, so each number in the paper traces to an experiment even
after the database has moved on. Every row names its experiment, system and
seed for the same reason.
"""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import TextIO

from django.utils import timezone

from .models import Experiment, ItemResult, MetricSnapshot

RESULT_COLUMNS = [
    "item_id",
    "external_id",
    "question",
    "gold_answer",
    "predicted_answer",
    "outcome",
    "is_correct",
    "is_harmful",
    "abstained",
    "osr",
    "latency_ms",
    "llm_calls",
    "evidence_status",
    "evidence_readiness_reasons",
    # Traceability columns, appended so existing readers keep their positions.
    "experiment_id",
    "system_key",
    "seed",
    "dataset_id",
    "slice",
    "run_id",
    "premise_detected",
    "reliability",
    "failure_type",
    "judge_source",
    "judge_label",
]


def latest_snapshot(experiment: Experiment) -> MetricSnapshot | None:
    return MetricSnapshot.objects.filter(experiment=experiment).order_by("-computed_at", "-id").first()


def write_results_csv(experiment: Experiment, stream: TextIO, snapshot: MetricSnapshot | None = None) -> int:
    """Write one row per item result; returns the number of rows."""
    snapshot = snapshot or latest_snapshot(experiment)
    provenance = (snapshot.metrics or {}).get("provenance", {}) if snapshot else {}
    readiness = "research_ready" if provenance.get("research_ready") else "development_only"
    readiness_reasons = "; ".join(provenance.get("reasons", []))
    system_key = experiment.system_config.key
    writer = csv.writer(stream)
    writer.writerow(RESULT_COLUMNS)
    count = 0
    for result in ItemResult.objects.filter(experiment=experiment).select_related("dataset_item__dataset"):
        item = result.dataset_item
        writer.writerow(
            [
                result.dataset_item_id,
                item.external_id,
                item.question,
                item.gold_answer,
                result.predicted_answer,
                result.outcome,
                result.is_correct,
                result.is_harmful,
                result.abstained,
                result.osr,
                result.latency_ms,
                result.llm_calls,
                readiness,
                readiness_reasons,
                experiment.id,
                system_key,
                experiment.seed,
                item.dataset_id,
                item.dataset.slice,
                result.pipeline_run_id or "",
                result.premise_detected,
                result.reliability,
                result.failure_type,
                result.judge_source,
                result.judge_label,
            ]
        )
        count += 1
    return count


def experiment_identity(experiment: Experiment) -> dict:
    """What ran: system, data, corpus, generator, seed and run configuration."""
    system = experiment.system_config
    corpus = experiment.corpus_version
    return {
        "id": str(experiment.id),
        "name": experiment.name,
        "status": experiment.status,
        "system": {"key": system.key, "name": system.name, "params": system.params},
        "datasets": [
            {
                "id": dataset.id,
                "name": dataset.name,
                "slice": dataset.slice,
                "split": dataset.split,
                "source": dataset.source,
                "item_count": dataset.item_count,
                "content_sha256": dataset.content_sha256,
            }
            for dataset in experiment.datasets.order_by("id")
        ],
        "corpus_version": {"id": corpus.id, "name": corpus.name} if corpus else None,
        "generator_model": experiment.generator_model,
        "seed": experiment.seed,
        "run_config": experiment.run_config,
        "items_done": experiment.items_done,
        "items_total": experiment.items_total,
        "created_at": experiment.created_at.isoformat(),
        "started_at": experiment.started_at.isoformat() if experiment.started_at else None,
        "finished_at": experiment.finished_at.isoformat() if experiment.finished_at else None,
        "notes": experiment.notes,
    }


def archive_experiment(experiment: Experiment, root: Path) -> Path | None:
    """Archive the experiment's latest metric snapshot; None if there is none or it is archived.

    Each snapshot gets its own folder, so re-scoring an experiment adds a new
    archive and never rewrites the old one.
    """
    snapshot = latest_snapshot(experiment)
    if snapshot is None:
        return None
    folder = root / str(experiment.id) / f"snapshot-{snapshot.id}"
    if folder.exists():
        return None
    # Write into a temporary folder and rename it, so a crash never leaves a half archive
    # that a later run would mistake for a finished one.
    partial = folder.with_name(folder.name + ".partial")
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    with (partial / "results.csv").open("x", encoding="utf-8", newline="") as handle:
        rows = write_results_csv(experiment, handle, snapshot)
    provenance = (snapshot.metrics or {}).get("provenance", {})
    metrics = {
        "experiment_id": str(experiment.id),
        "snapshot_id": snapshot.id,
        "computed_at": snapshot.computed_at.isoformat(),
        # Said up front so a development run can never be mistaken for paper evidence.
        "evidence_status": "research_ready" if provenance.get("research_ready") else "development_only",
        "evidence_readiness_reasons": provenance.get("reasons", []),
        # results.csv is the item results as stored when this archive was written.
        "n_result_rows": rows,
        "metrics": snapshot.metrics,
    }
    identity = {**experiment_identity(experiment), "archived_at": timezone.now().isoformat()}
    for name, content in (("metrics.json", metrics), ("experiment.json", identity)):
        with (partial / name).open("x", encoding="utf-8") as handle:
            json.dump(content, handle, indent=2, ensure_ascii=False, default=str)
    partial.rename(folder)
    return folder
