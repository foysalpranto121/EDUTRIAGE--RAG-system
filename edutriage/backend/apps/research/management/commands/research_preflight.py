"""Read-only local inventory; passing it never claims actual model execution."""

import importlib.util
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.artifacts import artifact_identity
from edutriage_core.retrieval.semantic import checkpoint_fingerprint

from apps.research.models import Dataset, GateCalibration, TriageModel


class Command(BaseCommand):
    help = "Inventory local research prerequisites without downloading or loading model weights."

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true", help="Exit nonzero on missing prerequisites.")

    def handle(self, *args, **options):
        modules = ["lightgbm", "numpy", "sklearn", "torch", "transformers", "sentence_transformers", "spacy"]
        dependencies = {name: importlib.util.find_spec(name) is not None for name in modules}
        paths = {
            "generator": settings.GENERATOR_MODEL_PATH,
            "embedding": settings.EMBEDDING_MODEL_PATH,
            "reranker": settings.RERANKER_MODEL_PATH,
            "internal_nli": Path(settings.VERIFIER_MODEL_DIR) / "nli",
            "claim_support": Path(settings.VERIFIER_MODEL_DIR) / "claim_support",
            "scope_nlp": settings.SCOPE_NLP_MODEL_PATH,
            "evaluation_nli": settings.EVALUATION_NLI_MODEL_DIR,
            "alignscore": settings.EVALUATION_ALIGN_CHECKPOINT,
            "alignscore_base": settings.EVALUATION_ALIGN_BASE_MODEL,
            "reliability": settings.RELIABILITY_CALIBRATOR_PATH,
            "offline_judge": settings.EVALUATION_JUDGE_MODEL_PATH,
        }
        artifacts, reasons = {}, []
        for name, path in paths.items():
            if Path(path).is_dir():
                try:
                    artifacts[name] = {
                        "path": str(path),
                        "available": True,
                        "sha256": checkpoint_fingerprint(path),
                    }
                except RuntimeError:
                    artifacts[name] = {"path": str(path), "available": False}
            else:
                artifacts[name] = artifact_identity(path)
            if not artifacts[name]["available"]:
                reasons.append("missing_artifact:" + name)
        reasons.extend(
            "missing_dependency:" + name for name, available in dependencies.items() if not available
        )
        if settings.PIPELINE_MODE != "real":
            reasons.append("pipeline_mode_is_not_real")
        if settings.RETRIEVAL_BACKEND != "semantic":
            reasons.append("semantic_retrieval_not_selected")
        if settings.VERIFIER_BACKEND != "neural":
            reasons.append("neural_verification_not_selected")
        if settings.EVALUATION_FAITHFULNESS_BACKEND != "alignscore":
            reasons.append("independent_faithfulness_not_selected")
        if not settings.RESEARCH_MEASURE_GPU:
            reasons.append("gpu_measurement_disabled")
        if not settings.EVALUATION_JUDGE_URL or not settings.EVALUATION_JUDGE_MODEL:
            reasons.append("offline_disagreement_judge_not_configured")
        if not TriageModel.objects.filter(is_active=True, training_dataset__split="train").exists():
            reasons.append("trained_triage_not_registered")
        if not GateCalibration.objects.filter(is_active=True, provenance__certified=True).exists():
            reasons.append("certified_gate_missing")
        datasets = list(
            Dataset.objects.exclude(content_sha256="").values(
                "id", "name", "split", "item_count", "content_sha256"
            )
        )
        if not datasets:
            reasons.append("frozen_datasets_missing")
        result = {
            "prerequisites_present": not reasons,
            "research_ready": False,
            "execution_status": "not_executed_by_preflight",
            "dependencies": dependencies,
            "artifacts": artifacts,
            "datasets": datasets,
            "reasons": reasons,
        }
        self.stdout.write(json.dumps(result, indent=2, allow_nan=False))
        if options["strict"] and reasons:
            raise CommandError("Research prerequisites are incomplete; see reasons above")
