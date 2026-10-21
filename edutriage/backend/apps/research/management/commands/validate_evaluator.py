"""Validate actual local inference against a frozen official AlignScore export."""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.artifacts import artifact_identity
from edutriage_core.research.evaluator_validation import build_validation_artifact, validate_reference

from pipeline_adapter.evaluation import LocalAlignScore


class Command(BaseCommand):
    help = "Run actual AlignScore inference against an attributed, pinned official nli_sp reference export."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reference",
            type=Path,
            required=True,
            help="Frozen JSON with real upstream scores, input pairs and execution provenance.",
        )
        parser.add_argument(
            "--output",
            type=Path,
            required=True,
            help="New validation artifact; existing files are never overwritten.",
        )
        parser.add_argument("--checkpoint", type=Path)
        parser.add_argument("--base-model", type=Path)
        parser.add_argument("--sentence-tokenizer", type=Path)
        parser.add_argument(
            "--absolute-tolerance",
            type=float,
            default=1e-5,
            help="Maximum pairwise error, predeclared before examining scores (hard maximum 0.001).",
        )

    def handle(self, *args, **options):
        target = options["output"]
        if target.exists():
            raise CommandError("Refusing to overwrite an evaluator validation artifact")
        try:
            reference = json.loads(options["reference"].read_text(encoding="utf-8"))
            if reference.get("test_only") is True:
                raise ValueError("Test fixtures cannot validate production evaluator fidelity")
            scorer = LocalAlignScore(
                options["checkpoint"] or settings.EVALUATION_ALIGN_CHECKPOINT,
                options["base_model"] or settings.EVALUATION_ALIGN_BASE_MODEL,
                sentence_tokenizer_path=options["sentence_tokenizer"]
                or getattr(
                    settings,
                    "EVALUATION_SENTENCE_TOKENIZER_PATH",
                    Path(settings.DATA_DIR) / "evaluation" / "nltk_data",
                ),
                # Validation itself must be possible before a certificate
                # exists. No API accepts supplied local scores or a fake model.
                validation_path=None,
            )
            rows = validate_reference(reference, scorer.identity())
            scores = [scorer(row["context"], row["claim"]) for row in rows]
            artifact = build_validation_artifact(
                reference,
                scores,
                scorer.identity(),
                absolute_tolerance=options["absolute_tolerance"],
                reference_file_sha256=artifact_identity(options["reference"])["sha256"],
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as handle:
                json.dump(artifact, handle, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
                handle.write("\n")
        except (OSError, ValueError, RuntimeError, ImportError, TypeError) as exc:
            raise CommandError(str(exc)) from exc
        if not artifact["passed"]:
            raise CommandError(
                f"Evaluator validation FAILED: max absolute error={artifact['max_absolute_error']:.8g}; "
                f"failed evidence retained at {target}"
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Validated {artifact['n_cases']} real-reference pairs: max error="
                f"{artifact['max_absolute_error']:.8g}; artifact={target}"
            )
        )
        self.stdout.write(
            "This checks fixed-case numerical fidelity, not human validity or benchmark representativeness."
        )
