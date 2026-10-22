"""Collect three-route TRAIN supervision and train a question-only B7 router.

On the 4 GB research laptop the generator and the independent evaluators
cannot be loaded at once, so collection can run in stages over one pending file:

    train_router --dataset ID --collect --evaluation-stage generate --collection-output pending.jsonl
    train_router --dataset ID --collect --evaluation-stage judge --collection-input pending.jsonl
    train_router --dataset ID --collect --evaluation-stage score --collection-input pending.jsonl \
        --collection-output routes.jsonl [--apply-metadata] [--collect-only]

The score stage evaluates exactly as unstaged collection does, with stored judge verdicts.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from edutriage_core.artifacts import ResearchConfigurationError
from edutriage_core.baselines.routing import collect_router_outcomes, label_router_outcomes, train_router
from edutriage_core.generation.errors import LLMError
from edutriage_core.metrics.judge import is_harmful
from edutriage_core.triage.training import canonical_sha256, write_artifact

from apps.curriculum.retrieval import documents_for_scope
from apps.research.models import Dataset, SystemConfig
from pipeline_adapter.evaluation import evaluate_correctness, evaluate_response, stored_judge_verdicts_only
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
        parser.add_argument(
            "--evaluation-stage",
            choices=["all", "generate", "judge", "score"],
            default="all",
            help="all: run and evaluate routes together; otherwise one stage of staged evaluation.",
        )
        parser.add_argument(
            "--collection-input", type=Path, help="The generate stage's pending file (judge, score)."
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
        stage = options["evaluation_stage"]
        if stage != "all" and not options["collect"]:
            raise CommandError("--evaluation-stage applies to --collect")
        if stage in {"generate", "judge"} and options["apply_metadata"]:
            raise CommandError("--apply-metadata needs evaluated routes (--evaluation-stage all or score)")
        pending = {}
        if stage in {"judge", "score"}:
            source = options["collection_input"]
            if source is None or not source.is_file():
                raise CommandError(
                    f"--evaluation-stage {stage} needs the generate stage's --collection-input"
                )
            for line in source.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    if not row.get("pending_evaluation"):
                        raise CommandError("--collection-input is not a generate-stage pending file")
                    pending[row["item_id"]] = row
        collection_path = options["collection_output"]
        if options["collect"] and stage != "judge" and (collection_path is None or collection_path.exists()):
            raise CommandError(
                "Collection needs a new --collection-output path; existing evidence is never overwritten"
            )
        system = SystemConfig.objects.filter(key="B7").first()
        if options["collect"] and system is None:
            raise CommandError("Register the B7 system first")
        rows, evidence = [], []
        source_runtime_identities = set()
        judged = 0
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

                        def evaluate(outcome, current_item=item, current_input=pipeline_input):
                            correct, source, label = evaluate_correctness(
                                outcome["short_answer"], current_item, strict=True
                            )
                            response = SimpleNamespace(
                                short_answer=outcome["short_answer"],
                                released=outcome["released"],
                                explanation=[
                                    {
                                        "text": sentence["text"],
                                        "citations": [
                                            {"chunk_id": chunk_id} for chunk_id in sentence["citations"]
                                        ],
                                    }
                                    for sentence in outcome["explanation"]
                                ],
                            )
                            # Independent corpus verification can judge a closed-book answer;
                            # lack of retrieval is not automatically a failed route.
                            measured = evaluate_response(response, current_input.documents, strict=True)
                            harmful = is_harmful(
                                outcome["outcome"],
                                outcome["released"],
                                is_answerable=current_item.is_answerable,
                                has_false_premise=current_item.has_false_premise,
                                premise_detected=outcome["premise_detected"],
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

                        if stage in {"judge", "score"} and item.pk not in pending:
                            raise ValueError(f"Item {item.pk} is missing from the pending file")
                        if stage == "judge":
                            for outcome in pending[item.pk]["outcomes"]:
                                evaluate_correctness(outcome["short_answer"], item, strict=True)
                                judged += 1
                            continue
                        if stage == "score":
                            with stored_judge_verdicts_only():
                                outcomes = label_router_outcomes(pending[item.pk]["outcomes"], evaluate)
                        else:
                            outcomes = collect_router_outcomes(
                                pipeline_input, runtime_factory, evaluate if stage == "all" else None
                            )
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
                            **({"pending_evaluation": True} if stage == "generate" else {}),
                        }
                    )
            if stage == "judge":
                self.stdout.write(f"Judged {judged} route answers; now run --evaluation-stage score")
                return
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
            if stage == "generate":
                self.stdout.write("Routes await evaluation: run --evaluation-stage judge, then score.")
                return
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
        except (ValueError, OSError, RuntimeError, LLMError, ResearchConfigurationError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Trained B7 compact router: {output}; CV macro F1={artifact['cv_metrics']['macro_f1']:.4f}"
            )
        )
        self.stdout.write(
            "Variant: TF-IDF/logistic + decomposition; not exact upstream T5-large/IRCoT reproduction."
        )
