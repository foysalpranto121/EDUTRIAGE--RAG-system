"""Run a handful of real questions through a real system end to end (Phase 8 "done when").

One test question per source and slice from the linked public import, plus an
optional far out-of-syllabus question, go through the configured system with
the real generator, retrieval and verifiers.  It records what actually ran
and how long it took.  It is a smoke check of the stack on this laptop, not
research evidence: nothing is trained, calibrated, reviewed or scored here.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.datasets.release import canonical_bytes

from apps.curriculum.models import Chapter, CorpusVersion
from apps.curriculum.retrieval import corpus_documents

STRATA = (("TQA", "S1"), ("SciQ", "S1"), ("OpenBookQA", "S2"), ("TQA", "S3"), ("TQA", "S4"))


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _pick(rows: list[dict], seed: int) -> list[dict]:
    ordered = sorted(
        rows,
        key=lambda row: hashlib.sha256(
            canonical_bytes([seed, row["source"], row["external_id"]])
        ).hexdigest(),
    )
    picked = []
    for source, slice_ in STRATA:
        match = next(
            (
                row
                for row in ordered
                if row["source"] == source and row["slice"] == slice_ and row["split"] == "test"
            ),
            None,
        )
        if match is not None:
            picked.append(match)
    return picked


class Command(BaseCommand):
    help = "Smoke-test a real system end to end on a few linked public questions (not research evidence)."

    def add_arguments(self, parser):
        parser.add_argument("--bundle", type=Path, required=True, help="The linked public curriculum import.")
        parser.add_argument("--corpus", type=int, required=True)
        parser.add_argument("--system", default="edutriage")
        parser.add_argument("--far-file", type=Path, help="Far out-of-syllabus candidates; one is added.")
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--output", type=Path, help="New JSON file; never overwritten.")

    def handle(self, *args, **options):
        from pipeline_adapter import registry

        if settings.PIPELINE_MODE != "real":
            raise CommandError("Set PIPELINE_MODE=real (and the research backends) for this process")
        output = options["output"] or (
            Path(settings.DATA_DIR)
            / "evaluation"
            / f"smoke-real-{options['system']}-{date.today():%Y%m%d}.json"
        )
        if output.exists():
            raise CommandError(f"{output} exists; smoke evidence is never overwritten")
        corpus = CorpusVersion.objects.filter(pk=options["corpus"]).first()
        if corpus is None:
            raise CommandError("Unknown corpus version")
        questions = _pick(_read_jsonl(options["bundle"] / "linked-questions.jsonl"), options["seed"])
        if options["far_file"]:
            far = _read_jsonl(options["far_file"])[0]
            book = corpus.textbooks.filter(source="TQA").first()
            last = Chapter.objects.filter(textbook=book).order_by("-number").first()
            questions.append({**far, "textbook_id": book.pk, "scope_max_chapter": last.number})
        documents = corpus_documents(corpus.pk)
        entry = registry.get(options["system"])
        runs = []
        for row in questions:
            steps = []
            pipeline_input = PipelineInput(
                run_id=str(uuid.uuid4()),
                question=row["question"],
                scope=PipelineScope(textbook_id=row["textbook_id"], max_chapter=row["scope_max_chapter"]),
                system=PipelineSystem(key=options["system"], params={}),
                corpus_version_id=corpus.pk,
                documents=[
                    doc
                    for doc in documents
                    if doc.textbook_id == row["textbook_id"]
                    and doc.chapter_number <= row["scope_max_chapter"]
                ],
                seed=options["seed"],
            )
            started = time.perf_counter()
            output_ = entry(pipeline_input, lambda run_id, step, steps=steps: steps.append(step))
            wall = time.perf_counter() - started
            provenance = output_.provenance or {}
            verifier = provenance.get("verifier", {})
            retrieval = provenance.get("retrieval", {})
            runs.append(
                {
                    "source": row["source"],
                    "slice": row["slice"],
                    "external_id": row["external_id"],
                    "question": row["question"],
                    "gold_answer": row.get("gold_answer"),
                    "outcome": output_.outcome,
                    "released": output_.released,
                    "short_answer": output_.short_answer,
                    "error": output_.error,
                    "wall_seconds": round(wall, 2),
                    "llm_calls": output_.cost.llm_calls,
                    "tokens_out": output_.cost.tokens_out,
                    "peak_vram_mb": output_.cost.peak_vram_mb,
                    "in_scope_chunks": len(pipeline_input.documents),
                    "trace": [
                        {
                            "stage": step.stage,
                            "summary": step.summary,
                            "duration_ms": step.duration_ms,
                            "signals": step.signals,
                        }
                        for step in steps
                    ],
                    "executed_checks": verifier.get("executed_checks"),
                    "verifier_fallbacks": verifier.get("fallback_checks"),
                    "retrieval": {
                        key: retrieval.get(key)
                        for key in (
                            "semantic_executed",
                            "rrf_executed",
                            "reranker_executed",
                            "vectors_encoded_on_demand",
                            "fallbacks",
                        )
                    },
                    "precomputed_index": (retrieval.get("precomputed_index") or {}).get("sha256"),
                }
            )
            stages: dict[str, float] = {}
            for step in steps:
                stages[step.stage] = stages.get(step.stage, 0.0) + step.duration_ms / 1000
            runs[-1]["stage_seconds"] = {stage: round(value, 2) for stage, value in stages.items()}
            runs[-1]["untraced_seconds"] = round(wall - sum(stages.values()), 2)
            self.stderr.write(
                f"{row['source']:10s} {row['slice']} {runs[-1]['outcome']:18s} {wall:6.1f}s "
                f"{output_.cost.llm_calls} calls  {row['question'][:60]}\n    "
                + " | ".join(f"{stage} {value:.1f}s" for stage, value in stages.items())
                + f" | untraced {runs[-1]['untraced_seconds']:.1f}s"
            )
        result = {
            "schema_version": 1,
            "kind": "real_pipeline_smoke",
            "status": "smoke_check_not_research_evidence",
            "date": date.today().isoformat(),
            "system": options["system"],
            "corpus_version_id": corpus.pk,
            "settings": {
                key: str(getattr(settings, key, ""))
                for key in (
                    "PIPELINE_MODE",
                    "RETRIEVAL_BACKEND",
                    "VERIFIER_BACKEND",
                    "LLM_SERVER_URL",
                    "LLM_MODEL",
                    "GENERATION_SHOW_ANSWER_OPTIONS",
                    "RESEARCH_MEASURE_GPU",
                    "RETRIEVAL_DEVICE",
                    "VERIFIER_DEVICE",
                    "VERIFIER_DTYPE",
                )
            },
            "notes": [
                "Untrained rule-based triage and an uncalibrated default gate: not research decisions.",
                "Answer options are hidden unless GENERATION_SHOW_ANSWER_OPTIONS is set.",
                "untraced_seconds is wall time outside traced stages; the first run includes model loading.",
            ],
            "runs": runs,
        }
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, default=str)
        self.stdout.write(str(output))
