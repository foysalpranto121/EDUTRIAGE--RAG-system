"""Collect three-route TRAIN supervision and train a question-only B7 router."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from edutriage_core.baselines.routing import collect_router_outcomes, train_router
from edutriage_core.generation.errors import LLMError
from edutriage_core.metrics.judge import is_harmful
from edutriage_core.triage.training import canonical_sha256, write_artifact

from apps.curriculum.retrieval import documents_for_scope
from apps.research.models import Dataset, SystemConfig
from pipeline_adapter.evaluation import evaluate_correctness, evaluate_response
from pipeline_adapter.experiment_runner import _pipeline_input
from pipeline_adapter.runtime import build_runtime


class Command(BaseCommand):
    help = "Collect three independently judged TRAIN routes and fit an auditable compact B7 router."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", type=int, action="append", required=True)
        parser.add_argument("--output", type=Path)
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--folds", type=int, default=5)
        parser.add_argument("--max-features", type=int, default=4096)
        parser.add_argument(
            "--collect", action="store_true", help="Actually run all three strategies on TRAIN."
        )
        parser.add_argument(
            "--collect-only", action="store_true", help="Save supervision without training yet."
        )
        parser.add_argument(
            "--collection-output", type=Path, help="New JSONL file retaining actual route evidence."
        )
        parser.add_argument(
            "--apply-metadata", action="store_true", help="Attach collected outcomes to TRAIN items."
        )

    def handle(self, *args, **options):
        ids = set(options["dataset"])
        datasets = list(Dataset.objects.filter(pk__in=ids).select_related("corpus_version").order_by("id"))
        if len(datasets) != len(ids) or any(dataset.split != "train" for dataset in datasets):
            raise CommandError("Router training/collection only accepts existing TRAIN datasets")
        if any(not dataset.content_sha256 for dataset in datasets):
            raise CommandError("Every training dataset requires a frozen imported content hash")
        if options["collect_only"] and not options["collect"]:
            raise CommandError("--collect-only requires --collect")
        if options["apply_metadata"] and not options["collect"]:
            raise CommandError("--apply-metadata requires --collect")
        collection_path = options["collection_output"]
        if options["collect"] and (collection_path is None or collection_path.exists()):
            raise CommandError(
                "Collection needs a new --collection-output path; existing evidence is never overwritten"
            )
        system = SystemConfig.objects.filter(key="B7").first()
        if options["collect"] and system is None:
            raise CommandError("Register the B7 system first")
        rows, evidence = [], []
        source_runtime_identities = set()
        try:
            for dataset in datasets:
                corpus = dataset.corpus_version
                if options["collect"] and corpus is None:
                    raise ValueError("Collection needs a frozen corpus linked to every dataset")
                documents = documents_for_scope(corpus, None) if options["collect"] else []
                for item in dataset.items.select_related("scope_max_chapter").order_by("id"):
                    if item.metadata.get("requires_slice_review"):
                        raise ValueError(
                            "Review public curriculum scope and slice labels before router training"
                        )
                    group = item.metadata.get("group_key")
                    if not group or not item.metadata.get("release_manifest_sha256"):
                        raise ValueError("Each item needs a frozen release identity and source-group key")
                    outcomes = item.metadata.get("routing_outcomes", [])
                    if options["collect"]:
                        if not item.scope_max_chapter_id:
                            raise ValueError("Every routing item needs an explicit learner scope")
                        experiment = SimpleNamespace(
                            system_config=system,
                            seed=options["seed"],
                            run_config={
                                "research_strict": True,
                                "research_purpose": "train",
                                "router_collection": True,
                            },
                        )
                        pipeline_input = _pipeline_input(experiment, item, corpus, documents)

                        def runtime_factory(current_input=pipeline_input):
                            return build_runtime(
                                system_key="B7",
                                params=current_input.system.params,
                                textbook_id=current_input.scope.textbook_id,
                                documents=current_input.documents,
                                corpus_version_id=current_input.corpus_version_id,
                                seed=options["seed"],
                            )

                        def evaluate(output, current_item=item, current_input=pipeline_input):
                            correct, source, label = evaluate_correctness(
                                output.short_answer, current_item, strict=True
                            )
                            response = SimpleNamespace(
                                short_answer=output.short_answer,
                                released=output.released,
                                explanation=[
                                    {
                                        "text": sentence.text,
                                        "citations": [
                                            {"chunk_id": citation.chunk_id} for citation in sentence.citations
                                        ],
                                    }
                                    for sentence in output.explanation
                                ],
                            )
                            # Independent corpus verification can judge a closed-book answer;
                            # lack of retrieval is not automatically a failed route.
                            measured = evaluate_response(response, current_input.documents, strict=True)
                            harmful = is_harmful(
                                output.outcome,
                                output.released,
                                is_answerable=current_item.is_answerable,
                                has_false_premise=current_item.has_false_premise,
                                premise_detected=output.premise is not None,
                                is_correct=correct,
                            )
                            if measured.get("claim_support_rate") is not None:
                                harmful = harmful or measured["claim_support_rate"] < 1.0
                            harmful = harmful or measured.get("answer_faithfulness_score", 0.0) < 0.5
                            return {
                                "correct": correct,
                                "harmful": bool(harmful),
                                "independent": True,
                                "judge_source": source,
                                "judge_label": label,
                                "evaluation": measured,
                            }

                        outcomes = collect_router_outcomes(pipeline_input, runtime_factory, evaluate)
                        if any(
                            row["generator"].get("models_reported_by_server") != [settings.LLM_MODEL]
                            for row in outcomes
                        ):
                            raise ValueError("Routing collection did not attest the configured generator")
                    for outcome in outcomes:
                        identity = outcome.get("runtime", {}).get("configuration_identity", {})
                        if not identity:
                            raise ValueError(
                                "Every routing candidate must retain its frozen runtime identity"
                            )
                        source_runtime_identities.add(canonical_sha256(identity))
                    rows.append({"question": item.question, "group": str(group), "outcomes": outcomes})
                    evidence.append(
                        {
                            "item_id": item.pk,
                            "dataset_id": dataset.pk,
                            "group_key": str(group),
                            "question": item.question,
                            "outcomes": outcomes,
                        }
                    )
            if len(source_runtime_identities) != 1:
                raise ValueError("A router artifact must use one frozen generator/corpus configuration")
            if options["collect"]:
                collection_path.parent.mkdir(parents=True, exist_ok=True)
                with collection_path.open("x", encoding="utf-8") as handle:
                    for row in evidence:
                        handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                if options["apply_metadata"]:
                    with transaction.atomic():
                        for row in evidence:
                            item = (
                                Dataset.objects.get(pk=row["dataset_id"])
                                .items.select_for_update()
                                .get(pk=row["item_id"])
                            )
                            item.metadata = {**item.metadata, "routing_outcomes": row["outcomes"]}
                            item.save(update_fields=["metadata"])
                self.stdout.write(f"Collected {len(rows)} real three-route records: {collection_path}")
            if options["collect_only"]:
                return
            artifact = train_router(
                rows,
                split="train",
                seed=options["seed"],
                n_folds=options["folds"],
                max_features=options["max_features"],
                source={
                    "dataset_ids": sorted(ids),
                    "dataset_hashes": {str(dataset.pk): dataset.content_sha256 for dataset in datasets},
                    "item_ids": [row["item_id"] for row in evidence],
                    "configuration_identity": evidence[0]["outcomes"][0]["runtime"]["configuration_identity"],
                },
            )
            output = options["output"] or Path(settings.DATA_DIR) / "models" / "adaptive_router.json"
            write_artifact(output, artifact)
        except (ValueError, OSError, RuntimeError, LLMError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Trained B7 compact router: {output}; CV macro F1={artifact['cv_metrics']['macro_f1']:.4f}"
            )
        )
        self.stdout.write(
            "Variant: TF-IDF/logistic + decomposition; not exact upstream T5-large/IRCoT reproduction."
        )
