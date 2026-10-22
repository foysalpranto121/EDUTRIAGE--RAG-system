"""Collect independently judged six-repair supervision from TRAIN only.

``--stage all`` generates and evaluates together. On the 4 GB research
laptop the generator and the independent evaluators cannot be loaded at once,
so collection runs in three stages over one pending file:

    collect_counterfactuals --dataset ID --stage generate --output pending.jsonl  # generator server
    collect_counterfactuals --dataset ID --stage judge --input pending.jsonl      # judge server only
    collect_counterfactuals --dataset ID --stage score --input pending.jsonl --output final.jsonl

The score stage evaluates exactly as ``--stage all`` does, reading the stored
judge verdicts, and writes the same records.
"""

import json
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from edutriage_core.artifacts import ResearchConfigurationError
from edutriage_core.metrics.judge import is_harmful
from edutriage_core.triage.collection import collect_counterfactual, label_counterfactual

from apps.research.models import Dataset, SystemConfig
from pipeline_adapter.evaluation import evaluate_correctness, evaluate_response, stored_judge_verdicts_only
from pipeline_adapter.experiment_runner import _pipeline_input
from pipeline_adapter.runtime import build_runtime


def _evaluator(item, pipeline_input):
    """The independent evaluation of one draft: gold correctness plus AlignScore faithfulness."""

    def evaluate(draft, chunk_ids, corrected):
        correct, source, label = evaluate_correctness(draft.get("short_answer", ""), item, strict=True)
        response = SimpleNamespace(
            short_answer=draft.get("short_answer", ""),
            explanation=draft.get("explanation", []),
            released=True,
        )
        chunk_ids = set(chunk_ids)
        measured = evaluate_response(
            response, [d for d in pipeline_input.documents if d.chunk_id in chunk_ids], strict=True
        )
        harmful = is_harmful(
            "premise_corrected" if corrected else "answered",
            True,
            is_answerable=item.is_answerable,
            has_false_premise=item.has_false_premise,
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

    return evaluate


class Command(BaseCommand):
    help = "Generate real TRAIN counterfactuals; no mock or internal-verifier labels accepted."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", type=int, required=True)
        parser.add_argument("--output", type=Path, help="New JSONL evidence file (all, generate, score).")
        parser.add_argument("--input", type=Path, help="The generate stage's pending file (judge, score).")
        parser.add_argument(
            "--stage",
            choices=["all", "generate", "judge", "score"],
            default="all",
            help="all: generate and evaluate together; otherwise one stage of staged evaluation.",
        )
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--system", choices=["edutriage", "B9"], default="edutriage")
        parser.add_argument(
            "--apply-metadata", action="store_true", help="Attach verified records for train_triage."
        )

    def handle(self, *args, **options):
        from apps.curriculum.retrieval import documents_for_scope

        stage = options["stage"]
        dataset = Dataset.objects.select_related("corpus_version").filter(pk=options["dataset"]).first()
        if (
            dataset is None
            or dataset.split != "train"
            or not dataset.content_sha256
            or not dataset.corpus_version_id
        ):
            raise CommandError("Use a frozen TRAIN dataset linked to its corpus version")
        if stage in {"all", "generate", "score"}:
            if options["output"] is None:
                raise CommandError(f"--stage {stage} needs --output")
            if options["output"].exists():
                raise CommandError("Refusing to overwrite an existing counterfactual artifact")
        if stage in {"judge", "score"} and (options["input"] is None or not options["input"].is_file()):
            raise CommandError(f"--stage {stage} needs the generate stage's --input file")
        if options["apply_metadata"] and stage not in {"all", "score"}:
            raise CommandError("--apply-metadata needs labelled records (--stage all or score)")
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
        items = {item.pk: item for item in dataset.items.select_related("scope_max_chapter").order_by("id")}
        try:
            if stage in {"all", "generate"}:
                rows = self._generate(
                    dataset, items, experiment, documents, system_key, variant, options, label=stage == "all"
                )
            else:
                rows = self._read_pending(options["input"], items, variant)
                if stage == "judge":
                    checked = self._judge(rows, items)
                    self.stdout.write(self.style.SUCCESS(f"Judged {checked} answers; now run --stage score"))
                    return
                with stored_judge_verdicts_only():
                    rows = [
                        {
                            "item_id": row["item_id"],
                            "group_key": row["group_key"],
                            **label_counterfactual(
                                {
                                    key: value
                                    for key, value in row.items()
                                    if key not in {"item_id", "group_key"}
                                },
                                _evaluator(
                                    items[row["item_id"]],
                                    _pipeline_input(
                                        experiment, items[row["item_id"]], dataset.corpus_version, documents
                                    ),
                                ),
                            ),
                        }
                        for row in rows
                    ]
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
        except (ValueError, RuntimeError, OSError, ResearchConfigurationError) as exc:
            raise CommandError(str(exc)) from exc
        if stage == "generate":
            self.stdout.write(
                self.style.SUCCESS(
                    f"Generated {len(rows)} TRAIN records awaiting evaluation: {options['output']}. "
                    "Stop the generator; run --stage judge, then --stage score."
                )
            )
            return
        self.stdout.write(
            self.style.SUCCESS(
                f"Collected {len(rows)} independently judged TRAIN records: {options['output']}"
            )
        )

    def _generate(self, dataset, items, experiment, documents, system_key, variant, options, *, label):
        rows = []
        for item in items.values():
            if item.metadata.get("requires_slice_review"):
                raise ValueError(
                    "Review public curriculum scope and slice labels before collecting research supervision"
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
            evaluate = _evaluator(item, pipeline_input) if label else None
            record = collect_counterfactual(pipeline_input, runtime, evaluate, variant=variant)
            if sorted(runtime.client.models) != [settings.LLM_MODEL]:
                raise ValueError("The server did not attest the configured generator model")
            record["counterfactual"]["generator"] = runtime.client.provenance()
            record["counterfactual"]["verifier"] = runtime.verifier.provenance()
            record["counterfactual"]["retrieval"] = runtime.retriever.provenance()
            rows.append({"item_id": item.pk, "group_key": item.metadata["group_key"], **record})
        return rows

    @staticmethod
    def _read_pending(path, items, variant):
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        for row in rows:
            if not row.get("pending_evaluation"):
                raise ValueError("The --input file is not a generate-stage pending file")
            if row.get("item_id") not in items:
                raise ValueError(f"Item {row.get('item_id')} is not in this dataset")
            if row["counterfactual"].get("variant") != variant:
                raise ValueError("The pending file was generated for a different --system")
        return rows

    @staticmethod
    def _judge(rows, items):
        """Settle every judge adjudication the score stage will need; store the verdicts."""
        checked = 0
        for row in rows:
            item = items[row["item_id"]]
            drafts = [row["counterfactual"]["draft"]] + [
                c["draft"] for c in row["counterfactual"]["candidates"]
            ]
            for draft in drafts:
                evaluate_correctness(draft.get("short_answer", ""), item, strict=True)
                checked += 1
        return checked
