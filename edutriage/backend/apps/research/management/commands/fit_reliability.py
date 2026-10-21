"""Fit reliability on independently labeled, uncensored calibration candidates."""

from __future__ import annotations

from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.gate.reliability import fit_reliability
from edutriage_core.triage.training import canonical_sha256, feature_vector, write_artifact

from apps.research.models import Dataset, DatasetItem, Experiment


class Command(BaseCommand):
    help = "Fit Platt reliability on an independent calibration subset, distinct from conformal calibration."

    def add_arguments(self, parser):
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument("--dataset", type=int)
        source.add_argument("--experiment")
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--variant", choices=["full", "generic"], default=None)

    def handle(self, *args, **options):
        experiment = None
        if options["experiment"]:
            try:
                experiment = (
                    Experiment.objects.prefetch_related("datasets").filter(pk=options["experiment"]).first()
                )
            except (ValueError, TypeError, ValidationError) as exc:
                raise CommandError("Invalid experiment id.") from exc
            if experiment is None or experiment.status != Experiment.Status.SUCCEEDED:
                raise CommandError("A completed calibration experiment is required.")
            datasets = list(experiment.datasets.all())
        else:
            datasets = list(Dataset.objects.filter(pk=options["dataset"]))
        if not datasets or any(dataset.split != Dataset.Split.CALIBRATION for dataset in datasets):
            raise CommandError("Platt fitting only accepts calibration datasets.")
        if any(not dataset.content_sha256 for dataset in datasets):
            raise CommandError("Every calibration dataset needs an immutable imported content hash.")
        features, labels, groups, item_ids, excluded_intrinsic_deferrals = [], [], [], [], []
        dataset_ids = [dataset.id for dataset in datasets]
        items = DatasetItem.objects.filter(dataset_id__in=dataset_ids).order_by("id")
        results = {}
        if experiment is not None:
            results = {
                result.dataset_item_id: result
                for result in experiment.item_results.select_related("pipeline_run").all()
            }
        identities = [
            result.pipeline_run.runtime_provenance.get("configuration_identity", {})
            for result in results.values()
            if result.pipeline_run_id
        ]
        configuration = (
            identities[0] if identities and len({canonical_sha256(row) for row in identities}) == 1 else {}
        )
        variant = options.get("variant") or (
            "generic" if experiment and experiment.system_config.key == "B9" else "full"
        )
        for item in items:
            metadata = item.metadata or {}
            if not isinstance(metadata, dict):
                raise CommandError(f"Item {item.id} metadata must be a JSON object.")
            if metadata.get("requires_slice_review"):
                raise CommandError(
                    f"Item {item.id} requires curriculum scope and slice review before Platt fitting."
                )
            if metadata.get("calibration_role") != "platt_fit":
                raise CommandError(f"Item {item.id} must be reserved for calibration_role=platt_fit.")
            label = metadata.get("reliability_label")
            label_source = metadata.get("reliability_label_source")
            values = metadata.get("reliability_features")
            if experiment is not None:
                result = results.get(item.id)
                if result is None or not result.pipeline_run_id:
                    raise CommandError(f"Item {item.id} has no recorded Platt-fit source run.")
                provenance = result.pipeline_run.runtime_provenance or {}
                snapshot = provenance.get("dataset_snapshot", {})
                recorded_metadata = snapshot.get("metadata", {})
                if recorded_metadata.get("requires_slice_review"):
                    raise CommandError(f"Item {item.id} was unreviewed when its candidate was generated.")
                if (
                    provenance.get("research_purpose") != "platt_fit"
                    or snapshot.get("split") != "calibration"
                    or snapshot.get("content_sha256") != item.dataset.content_sha256
                    or recorded_metadata.get("calibration_role") != "platt_fit"
                ):
                    raise CommandError(
                        f"Item {item.id} needs a frozen calibration candidate recorded for platt_fit; "
                        "gate_calibration runs cannot be reused."
                    )
                if result is None or metadata.get("reliability_run_id") != str(result.pipeline_run_id):
                    # A human label for an older candidate cannot be silently
                    # reused for a different generator run of the question.
                    label_source = None
                gate = (
                    result.pipeline_run.trace_steps.filter(stage="gate").order_by("-order").first()
                    if result is not None and result.pipeline_run_id
                    else None
                )
                values = (gate.payload or {}).get("reliability_features") if gate is not None else None
                candidate = (
                    (getattr(result.pipeline_run, "runtime_provenance", {}) or {}).get(
                        "candidate_evaluation", {}
                    )
                    if result is not None and result.pipeline_run_id
                    else {}
                )
                if candidate.get("intrinsic_deferral") is True:
                    excluded_intrinsic_deferrals.append(item.id)
                    continue
                candidate_source = candidate.get("judge_source")
                if candidate_source == "rule" and candidate.get("judge_label") == "normalized-exact":
                    candidate_source = "exact"
                if candidate_source == "rule" and candidate.get("judge_label") == "structural-unanswerable":
                    candidate_source = "structural"
                if candidate.get("independent") is True and candidate_source in {
                    "nli",
                    "llm",
                    "human",
                    "independent_nli",
                    "independent_llm",
                    "exact",
                    "structural",
                }:
                    if type(candidate.get("correct")) is bool and type(candidate.get("harmful")) is bool:
                        label = candidate["correct"] and not candidate["harmful"]
                        label_source = "independent_" + candidate_source.removeprefix("independent_")
                    elif type(candidate.get("harmless")) is bool:
                        label = candidate["harmless"]
                        label_source = "independent_" + candidate_source.removeprefix("independent_")
            if type(label) is not bool or label_source not in {
                "human",
                "independent_human",
                "independent_nli",
                "independent_llm",
                "independent_exact",
                "independent_structural",
            }:
                raise CommandError(
                    f"Item {item.id} needs independent boolean candidate judgments. "
                    "Labels must judge the candidate before any gate deferral."
                )
            if not isinstance(values, dict) or not values:
                raise CommandError(
                    f"Item {item.id} has no recorded uncensored candidate reliability_features."
                )
            try:
                feature_vector(values, variant=variant)
            except (ValueError, TypeError) as exc:
                raise CommandError(f"Item {item.id}: {exc}") from exc
            features.append(values)
            labels.append(label)
            group = metadata.get("group_key") or metadata.get("group")
            if not group:
                group = (
                    f"lesson:{item.lesson_id}"
                    if item.lesson_id
                    else "question:" + canonical_sha256(" ".join(item.question.lower().split()))
                )
            groups.append(str(group))
            item_ids.append(item.id)
        try:
            artifact = fit_reliability(
                features,
                labels,
                split="calibration",
                groups=groups,
                source={
                    "dataset_ids": dataset_ids,
                    "dataset_hashes": {str(dataset.id): dataset.content_sha256 for dataset in datasets},
                    "item_ids": item_ids,
                    "excluded_intrinsic_deferrals": excluded_intrinsic_deferrals,
                    "experiment_id": str(experiment.id) if experiment else None,
                    "label_source": "independent_candidate_judgments",
                    "configuration_identity": configuration,
                },
                variant=variant,
            )
            output = write_artifact(options["output"], artifact).resolve()
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(f"Fitted Platt calibration on {len(labels)} independent rows: {output}")
        )
        self.stdout.write(
            "Keep these dataset/item groups out of the subsequent conformal threshold calibration."
        )
