"""Collect independently judged six-repair supervision from TRAIN only."""

import json
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from edutriage_core.metrics.judge import is_harmful
from edutriage_core.triage.collection import collect_counterfactual

from apps.research.models import Dataset, SystemConfig
from pipeline_adapter.evaluation import evaluate_correctness, evaluate_response
from pipeline_adapter.experiment_runner import _pipeline_input
from pipeline_adapter.runtime import build_runtime


class Command(BaseCommand):
    help = "Generate real TRAIN counterfactuals; no mock or internal-verifier labels accepted."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", type=int, required=True)
        parser.add_argument("--output", type=Path, required=True, help="New JSONL evidence file.")
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--system", choices=["edutriage", "B9"], default="edutriage")
        parser.add_argument(
            "--apply-metadata", action="store_true", help="Attach verified records for train_triage."
        )

    def handle(self, *args, **options):
        from apps.curriculum.retrieval import documents_for_scope

        dataset = Dataset.objects.select_related("corpus_version").filter(pk=options["dataset"]).first()
        if (
            dataset is None
            or dataset.split != "train"
            or not dataset.content_sha256
            or not dataset.corpus_version_id
        ):
            raise CommandError("Use a frozen TRAIN dataset linked to its corpus version")
        if options["output"].exists():
            raise CommandError("Refusing to overwrite an existing counterfactual artifact")
        system_key = options["system"]
        variant = "generic" if system_key == "B9" else "full"
        system = SystemConfig.objects.filter(key=system_key).first()
        if system is None:
            raise CommandError(f"Register the {system_key} system first")
        experiment = SimpleNamespace(
            system_config=system,
            run_config={"research_strict": True, "research_purpose": "train"},
            seed=options["seed"],
        )
        documents = documents_for_scope(dataset.corpus_version, None)
        rows = []
        try:
            for item in dataset.items.select_related("scope_max_chapter").order_by("id"):
                if item.metadata.get("requires_slice_review"):
                    raise ValueError(
                        "Review public curriculum scope and slice labels "
                        "before collecting research supervision"
                    )
                if not item.scope_max_chapter_id or not item.metadata.get("group_key"):
                    raise ValueError("Every training item needs an explicit learner scope and source group")
                pipeline_input = _pipeline_input(experiment, item, dataset.corpus_version, documents)
                runtime = build_runtime(
                    system_key=system_key,
                    params=pipeline_input.system.params,
                    textbook_id=pipeline_input.scope.textbook_id,
                    documents=pipeline_input.documents,
                    seed=options["seed"],
                    corpus_version_id=dataset.corpus_version_id,
                )

                def evaluate(draft, passages, corrected, current_item=item, current_input=pipeline_input):
                    correct, source, label = evaluate_correctness(
                        draft.get("short_answer", ""), current_item, strict=True
                    )
                    response = SimpleNamespace(
                        short_answer=draft.get("short_answer", ""),
                        explanation=draft.get("explanation", []),
                        released=True,
                    )
                    chunk_ids = {p["chunk_id"] for p in passages}
                    measured = evaluate_response(
                        response, [d for d in current_input.documents if d.chunk_id in chunk_ids], strict=True
                    )
                    harmful = is_harmful(
                        "premise_corrected" if corrected else "answered",
                        True,
                        is_answerable=current_item.is_answerable,
                        has_false_premise=current_item.has_false_premise,
                        premise_detected=corrected,
                        is_correct=correct,
                    )
                    harmful = (
                        harmful
                        or measured.get("claim_support_rate") != 1.0
                        or measured.get("answer_faithfulness_score", 0) < 0.5
                    )
                    return {
                        "correct": correct,
                        "harmful": harmful,
                        "independent": True,
                        "judge_source": source,
                        "judge_label": label,
                        **measured,
                    }

                record = collect_counterfactual(pipeline_input, runtime, evaluate, variant=variant)
                if sorted(runtime.client.models) != [settings.LLM_MODEL]:
                    raise ValueError("The server did not attest the configured generator model")
                record["counterfactual"]["generator"] = runtime.client.provenance()
                record["counterfactual"]["verifier"] = runtime.verifier.provenance()
                record["counterfactual"]["retrieval"] = runtime.retriever.provenance()
                rows.append({"item_id": item.pk, "group_key": item.metadata["group_key"], **record})
            with options["output"].open("x", encoding="utf-8") as handle:
                for row in rows:
                    handle.write(json.dumps(row, allow_nan=False) + "\n")
            if options["apply_metadata"]:
                with transaction.atomic():
                    for row in rows:
                        item = dataset.items.select_for_update().get(pk=row["item_id"])
                        supervision = {"signals": row["signals"], "counterfactual": row["counterfactual"]}
                        item.metadata = (
                            {**item.metadata, "generic_triage": supervision}
                            if variant == "generic"
                            else {**item.metadata, **supervision}
                        )
                        item.save(update_fields=["metadata"])
        except (ValueError, RuntimeError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Collected {len(rows)} independently judged TRAIN records: {options['output']}"
            )
        )
