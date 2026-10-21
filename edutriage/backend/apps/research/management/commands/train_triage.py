"""Train a versioned triage policy from independently judged counterfactuals."""

from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from edutriage_core.triage.training import (
    canonical_sha256,
    select_counterfactual_label,
    train_policy,
    write_artifact,
)

from apps.research.models import Dataset, TriageModel

INDEPENDENT_SOURCES = {"human", "independent_nli", "independent_llm", "independent_protocol_and_alignscore"}


class Command(BaseCommand):
    help = "Train group-validated LightGBM on train-only counterfactual action labels."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", type=int, required=True)
        parser.add_argument("--output", type=Path)
        parser.add_argument("--model-version")
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--folds", type=int, default=5)
        parser.add_argument("--rounds", type=int, default=100)
        parser.add_argument("--activate", action="store_true")
        parser.add_argument("--variant", choices=["full", "generic"], default="full")
        parser.add_argument(
            "--allow-annotated-labels",
            action="store_true",
            help="Use human action annotations instead of counterfactuals; recorded explicitly.",
        )

    def handle(self, *args, **options):
        dataset = Dataset.objects.filter(pk=options["dataset"]).first()
        if dataset is None:
            raise CommandError("No dataset with that id.")
        if dataset.split != Dataset.Split.TRAIN:
            raise CommandError("Triage training only accepts the train split.")
        if not dataset.content_sha256:
            raise CommandError(
                "Import an immutable training release before training; dataset hash is missing."
            )
        rows = []
        item_ids = []
        variant = options["variant"]
        for item in dataset.items.select_related("lesson").order_by("id"):
            item_metadata = item.metadata or {}
            if not isinstance(item_metadata, dict):
                raise CommandError(f"Item {item.id} metadata must be a JSON object.")
            if item_metadata.get("requires_slice_review"):
                raise CommandError(
                    f"Item {item.id} requires curriculum scope and slice review before triage training."
                )
            metadata = item_metadata.get("generic_triage", {}) if variant == "generic" else item_metadata
            if not isinstance(metadata, dict):
                raise CommandError(f"Item {item.id} needs a valid {variant} supervision object.")
            counterfactual = metadata.get("counterfactual")
            try:
                if options["allow_annotated_labels"]:
                    if metadata.get("triage_label_source") != "human":
                        raise ValueError("Explicit action annotations must identify a human label source.")
                    action = metadata.get("triage_action")
                else:
                    if not isinstance(counterfactual, dict):
                        raise ValueError("Record all-repair counterfactual judgments before training.")
                    if counterfactual.get("variant", "full") != variant:
                        raise ValueError("The recorded counterfactuals belong to another triage variant.")
                    if counterfactual.get("judge_source") not in INDEPENDENT_SOURCES:
                        raise ValueError(
                            "Counterfactual judgments must use an independent NLI/LLM judge or human."
                        )
                    action = select_counterfactual_label(
                        draft_correct=counterfactual.get("draft_correct"),
                        draft_harmful=counterfactual.get("draft_harmful"),
                        candidates=counterfactual.get("candidates", []),
                        out_of_syllabus=(
                            dataset.slice == Dataset.Slice.S4 or metadata.get("out_of_syllabus") is True
                        ),
                        variant=variant,
                    )
                group = item_metadata.get("group_key") or item_metadata.get("group")
                if not group:
                    group = (
                        f"lesson:{item.lesson_id}"
                        if item.lesson_id
                        else "question:" + canonical_sha256(" ".join(item.question.lower().split()))
                    )
                rows.append({"signals": metadata.get("signals"), "action": action, "group": str(group)})
                item_ids.append(item.id)
            except (ValueError, TypeError, KeyError) as exc:
                raise CommandError(f"Item {item.id}: {exc}") from exc
        try:
            artifact = train_policy(
                rows,
                split=dataset.split,
                seed=options["seed"],
                n_folds=options["folds"],
                rounds=options["rounds"],
                source={
                    "dataset_ids": [dataset.id],
                    "content_sha256": dataset.content_sha256,
                    "item_ids": item_ids,
                    "variant": variant,
                },
                label_method="supervised_annotations"
                if options["allow_annotated_labels"]
                else "counterfactual_all_repairs",
                variant=variant,
            )
            version = options["model_version"] or ("lgbm-" + artifact["artifact_sha256"][:16])
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}", version):
                raise ValueError(
                    "Model versions must be short identifiers using letters, numbers, '.', '_' or '-'."
                )
            if TriageModel.objects.filter(version=version).exists():
                raise ValueError(
                    "Choose a new version of at most 50 characters; that version may already exist."
                )
            output = options["output"] or Path(settings.DATA_DIR) / "models" / f"triage-{version}.json"
            output = write_artifact(output, artifact).resolve()
            with transaction.atomic():
                if options["activate"]:
                    active = TriageModel.objects.filter(is_active=True)
                    if variant == "generic":
                        active = active.filter(cv_metrics__variant="generic")
                    else:
                        active = active.filter(
                            Q(cv_metrics__variant="full") | Q(cv_metrics__variant__isnull=True)
                        )
                    active.update(is_active=False)
                registry = TriageModel.objects.create(
                    version=version,
                    training_dataset=dataset,
                    file_path=str(output),
                    cv_metrics=artifact["cv_metrics"],
                    is_active=options["activate"],
                )
        except (ValueError, OSError, ImportError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Registered {registry.version}: {len(rows)} rows, "
                f"group-CV macro F1={artifact['cv_metrics']['macro_f1']:.4f}; {output}"
            )
        )
