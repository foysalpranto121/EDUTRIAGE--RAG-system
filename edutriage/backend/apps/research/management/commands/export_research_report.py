"""Export recorded research evidence and paired proposal statistics."""

from __future__ import annotations

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.metrics.metrics import METRIC_NAMES, MetricInput
from edutriage_core.research.report import (
    COMPARISON_METRICS,
    DEFAULT_RESAMPLES,
    RunEvidence,
    build_research_report,
)

from apps.annotation.models import AnnotationItem, AnnotationTask
from apps.research.models import Experiment


class Command(BaseCommand):
    help = "Export source-provenanced runs, paired bootstrap/McNemar/Holm statistics and actual human counts."

    def add_arguments(self, parser):
        parser.add_argument(
            "--experiment", action="append", required=True, help="Completed experiment UUID; repeat."
        )
        parser.add_argument(
            "--annotation-task", action="append", type=int, default=[], help="Actual human task; repeat."
        )
        parser.add_argument("--output", help="New output JSON path. Omit to write JSON to stdout.")
        parser.add_argument("--resamples", type=int, default=DEFAULT_RESAMPLES)
        parser.add_argument(
            "--metric", action="append", choices=METRIC_NAMES, help="Bootstrap metric; repeat."
        )
        parser.add_argument("--seed", type=int, default=42, help="Statistical bootstrap seed.")
        parser.add_argument(
            "--paper-ready", action="store_true", help="Refuse incomplete runtime/human/statistical evidence."
        )

    def handle(self, *args, **options):
        runs, experiments = [], []
        try:
            for experiment_id in options["experiment"]:
                experiment = Experiment.objects.select_related("system_config").get(pk=experiment_id)
                experiments.append(experiment)
                snapshot = experiment.metric_snapshots.order_by("-computed_at").first()
                metrics = snapshot.metrics if snapshot else {}
                items, judges, judge_labels = {}, {}, {}
                for result in experiment.item_results.select_related(
                    "dataset_item", "dataset_item__dataset", "pipeline_run"
                ):
                    item, key = result.dataset_item, str(result.dataset_item_id)
                    pipeline = result.pipeline_run
                    runtime_provenance = (pipeline.runtime_provenance or {}) if pipeline else {}
                    evaluation = runtime_provenance.get("evaluation") or {}
                    extra = {"id": result.dataset_item_id, **evaluation}
                    extra["candidate_evaluation"] = runtime_provenance.get("candidate_evaluation", {})
                    if pipeline is not None:
                        extra.update(
                            {
                                name: getattr(pipeline, name, None)
                                for name in ("tokens_in", "tokens_out", "peak_vram_mb")
                            }
                        )
                        extra["peak_vram_mb"] = runtime_provenance.get("gpu_measurement", {}).get(
                            "peak_vram_mb"
                        )
                        extra["stage_latency_ms"] = (runtime_provenance.get("measurement") or {}).get(
                            "stage_latency_ms"
                        )
                    items[key] = MetricInput(
                        outcome=result.outcome,
                        is_correct=result.is_correct,
                        is_harmful=result.is_harmful,
                        abstained=result.abstained,
                        premise_detected=result.premise_detected,
                        is_answerable=item.is_answerable,
                        has_false_premise=item.has_false_premise,
                        osr=result.osr,
                        latency_ms=result.latency_ms,
                        llm_calls=result.llm_calls,
                        reliability=result.reliability if result.reliability is not None else 0.0,
                        slice=item.dataset.slice,
                        failure_type=result.failure_type,
                        extra=extra,
                    )
                    judges[key] = result.judge_source
                    judge_labels[key] = result.judge_label
                expected = set(
                    str(pk) for pk in experiment.datasets.values_list("items__id", flat=True) if pk
                )
                if set(items) != expected:
                    raise ValueError(
                        f"Experiment {experiment_id} does not contain exactly its frozen dataset items."
                    )
                runs.append(
                    RunEvidence(
                        experiment_id=str(experiment.pk),
                        system=experiment.system_config.key,
                        seed=experiment.seed,
                        items=items,
                        judges=judges,
                        judge_labels=judge_labels,
                        provenance=metrics.get("provenance", {}),
                        metrics=metrics,
                        status=experiment.status,
                    )
                )
            task_ids = set(options["annotation_task"])
            if set(AnnotationTask.objects.filter(pk__in=task_ids).values_list("pk", flat=True)) != task_ids:
                raise ValueError("An annotation task ID does not exist.")
            experiment_ids = {experiment.pk for experiment in experiments}
            dataset_ids = {
                pk for experiment in experiments for pk in experiment.datasets.values_list("pk", flat=True)
            }
            units = []
            seen_sources = set()
            annotation_items = (
                AnnotationItem.objects.filter(task_id__in=task_ids)
                .select_related(
                    "task", "source_item_result__experiment__system_config", "source_dataset_item"
                )
                .prefetch_related("annotations")
            )
            for item in annotation_items:
                result = item.source_item_result
                if result is not None:
                    if result.experiment_id not in experiment_ids:
                        continue
                    source_id = f"result:{result.pk}"
                    system = result.experiment.system_config.key
                elif item.source_dataset_item_id:
                    if item.source_dataset_item.dataset_id not in dataset_ids:
                        continue
                    source_id = f"dataset_item:{item.source_dataset_item_id}"
                    system = ""
                else:
                    # Unlinked payloads cannot verify which paper run was rated.
                    continue
                key = (item.task.type, source_id)
                if key in seen_sources:
                    raise ValueError("The same source was included in multiple annotation tasks of one type.")
                seen_sources.add(key)
                units.append(
                    {
                        "task_type": item.task.type,
                        "source_id": source_id,
                        "system": system,
                        "blind": item.task.blind,
                        "ratings_by_rater": {
                            str(annotation.annotator_id): annotation.labels
                            for annotation in item.annotations.all()
                        },
                        "automatic_label": (
                            (item.payload or {}).get("automatic_judge_label")
                            if "automatic_judge_label" in (item.payload or {})
                            else str(result.is_correct).lower()
                            if result is not None and result.is_correct is not None
                            else None
                        ),
                        "adjudicated_label": (item.payload or {}).get("adjudicated_label"),
                    }
                )
            report = build_research_report(
                runs,
                resamples=options["resamples"],
                seed=options["seed"],
                human_units=units,
                comparison_metrics=options.get("metric") or COMPARISON_METRICS,
            )
        except Experiment.DoesNotExist as exc:
            raise CommandError("An experiment ID does not exist.") from exc
        except (ValueError, TypeError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        # The ablation table is dev-split evidence and has no human study.
        ablation_report = report["evidence_scope"] == "dev"
        complete = (
            report["ablation_evidence_complete"] if ablation_report else report["paper_evidence_complete"]
        )
        if options["paper_ready"] and not complete:
            reasons = list(report["runtime_evidence_reasons"])
            if not ablation_report:
                reasons += report["human_evaluation"]["reasons"]
            if not report["statistical_requirements_complete"]:
                reasons.append("bootstrap_resamples_below_10000")
            raise CommandError("Paper-ready export refused: " + "; ".join(reasons))
        rendered = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
        if options["output"]:
            try:
                with Path(options["output"]).open("x", encoding="utf-8") as handle:
                    handle.write(rendered + "\n")
            except OSError as exc:
                raise CommandError(str(exc)) from exc
            self.stdout.write(self.style.SUCCESS(f"Research evidence report written to {options['output']}."))
        else:
            self.stdout.write(rendered)
