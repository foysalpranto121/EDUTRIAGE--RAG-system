"""Read-only local inventory; passing it never claims actual model execution."""

import hashlib
import importlib.util
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.artifacts import artifact_identity
from edutriage_core.baselines.routing import LearnedRouter
from edutriage_core.gate.reliability import load_calibrator
from edutriage_core.research.evaluator_validation import (
    ALIGN_ALGORITHM,
    canonical_sha256,
    verify_validation_artifact,
)
from edutriage_core.retrieval.semantic import checkpoint_fingerprint
from edutriage_core.triage.policy import schema_for_variant
from edutriage_core.triage.training import canonical_sha256 as policy_sha256

from apps.research.models import Dataset, GateCalibration, TriageModel


def _directory_artifact(path, kind):
    """Structural inventory only; a plan/README/partial is not a usable model."""
    root = Path(path)
    files = {
        item.relative_to(root).as_posix()
        for item in root.rglob("*")
        if item.is_file() and item.stat().st_size > 0
    }
    files = {name for name in files if not name.endswith(".partial")}
    if kind == "punkt":
        if "abbrev_types.txt" not in files:
            root = root / "tokenizers" / "punkt_tab" / "english"
            files = {item.name for item in root.glob("*") if item.is_file() and item.stat().st_size > 0}
        required = {"abbrev_types.txt", "collocations.tab", "sent_starters.txt", "ortho_context.tab"}
        complete = required <= files
    elif kind == "spacy":
        complete = {"config.cfg", "meta.json", "tokenizer", "vocab/strings.json"} <= files
    else:
        tokenizer = "tokenizer.json" in files or "spm.model" in files or "sentencepiece.bpe.model" in files
        tokenizer = tokenizer or "vocab.txt" in files or {"vocab.json", "merges.txt"} <= files
        complete = "config.json" in files and tokenizer
        if kind == "transformer":
            weights = bool({"model.safetensors", "pytorch_model.bin"} & files)
            for index_name in ("model.safetensors.index.json", "pytorch_model.bin.index.json"):
                if index_name in files:
                    index = json.loads((root / index_name).read_text(encoding="utf-8"))
                    shards = set(index.get("weight_map", {}).values())
                    weights = weights or bool(shards and shards <= files)
            complete = complete and weights
    result = {"path": str(root), "available": bool(complete), "check": "structure_and_content_hash_only"}
    if complete:
        result["sha256"] = checkpoint_fingerprint(root)
    else:
        result["reason"] = "required_files_missing_or_partial"
    return result


def _policy_inventory(row, variant):
    result = {"id": row.pk, **artifact_identity(row.file_path)}
    try:
        data = json.loads(Path(row.file_path).read_text(encoding="utf-8"))
        actions, features = schema_for_variant(variant)
        training = data.get("training", {})
        body = {key: value for key, value in data.items() if key != "artifact_sha256"}
        if (
            data.get("model_type") != "lightgbm_multiclass"
            or data.get("variant", "full") != variant
            or tuple(data.get("actions", [])) != actions
            or tuple(data.get("feature_names", [])) != features
            or set(data.get("class_actions", [])) != set(actions)
            or training.get("split") != "train"
            or training.get("label_method") != "counterfactual_all_repairs"
            or training.get("missing_actions", ["unknown"])
            or training.get("source", {}).get("variant", "full") != variant
            or data.get("cv_metrics", {}).get("n_folds") != 5
            or not isinstance(data.get("model_text"), str)
            or not data["model_text"].strip()
            or data.get("artifact_sha256") != policy_sha256(body)
            or data.get("model_sha256") != hashlib.sha256(data.get("model_text", "").encode()).hexdigest()
        ):
            raise ValueError(
                "train-only variant-specific counterfactual/CV/schema/checksum attestation missing"
            )
        result["variant"] = variant
        result["check"] = "registered_metadata_and_text_checksums_not_booster_execution"
    except (OSError, ValueError, TypeError, KeyError) as exc:
        result.update(available=False, reason=str(exc))
    return result


def _align_identity(artifacts):
    """Reconstruct the production identity without allocating the evaluator."""
    from edutriage_core.research import evaluator_validation

    from pipeline_adapter import evaluation

    return {
        "algorithm": ALIGN_ALGORITHM,
        "checkpoint_sha256": artifacts["alignscore"].get("sha256"),
        "base_model_sha256": artifacts["alignscore_base"].get("sha256"),
        "sentence_tokenizer_sha256": artifacts["sentence_tokenizer"].get("sha256"),
        "implementation_sha256": canonical_sha256(
            {
                "adapter": artifact_identity(evaluation.__file__)["sha256"],
                "aggregation": artifact_identity(evaluator_validation.__file__)["sha256"],
            }
        ),
        "package_versions": {name: version(name) for name in ("torch", "transformers", "nltk")},
        "batch_size": getattr(settings, "EVALUATION_ALIGN_BATCH_SIZE", 1),
        "device": str(getattr(settings, "EVALUATION_ALIGN_DEVICE", "cpu")),
    }


class Command(BaseCommand):
    help = "Inventory local research prerequisites without downloading or loading model weights."

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true", help="Exit nonzero on missing prerequisites.")

    def handle(self, *args, **options):
        modules = [
            "lightgbm",
            "numpy",
            "sklearn",
            "torch",
            "transformers",
            "sentence_transformers",
            "spacy",
            "nltk",
        ]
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
            "generic_reliability": settings.GENERIC_RELIABILITY_CALIBRATOR_PATH,
            "adaptive_router": settings.ADAPTIVE_ROUTER_PATH,
            "alignscore_validation": settings.EVALUATION_ALIGN_VALIDATION_PATH,
            "sentence_tokenizer": settings.EVALUATION_SENTENCE_TOKENIZER_PATH,
            "claim_sentence_tokenizer": settings.CLAIM_SUPPORT_SENTENCE_TOKENIZER_PATH,
            "offline_judge": settings.EVALUATION_JUDGE_MODEL_PATH,
        }
        artifacts, reasons = {}, []
        for name, path in paths.items():
            directory_kind = {
                "embedding": "transformer",
                "reranker": "transformer",
                "internal_nli": "transformer",
                "claim_support": "transformer",
                "evaluation_nli": "transformer",
                "scope_nlp": "spacy",
                "alignscore_base": "tokenizer_only",
                "sentence_tokenizer": "punkt",
                "claim_sentence_tokenizer": "punkt",
            }.get(name)
            try:
                artifacts[name] = (
                    _directory_artifact(path, directory_kind) if directory_kind else artifact_identity(path)
                )
                if artifacts[name]["available"] and name in {"reliability", "generic_reliability"}:
                    data = load_calibrator(path)
                    expected = "generic" if name == "generic_reliability" else "full"
                    if data.get("variant", "full") != expected:
                        raise ValueError("Use a separately fitted matching-variant Platt calibrator")
                    artifacts[name]["variant"] = expected
                if artifacts[name]["available"] and name == "adaptive_router":
                    data = LearnedRouter.load(path).provenance()
                    if data.get("cv_metrics", {}).get("n_folds") != 5:
                        raise ValueError("B7 needs grouped five-fold router training")
                    artifacts[name]["training"] = data["training"]
                    artifacts[name]["variant"] = data["variant"]
            except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
                artifacts[name] = {"path": str(path), "available": False, "reason": str(exc)}
            if not artifacts[name]["available"]:
                reasons.append("missing_artifact:" + name)
        if artifacts["alignscore_validation"]["available"]:
            try:
                data = json.loads(Path(settings.EVALUATION_ALIGN_VALIDATION_PATH).read_text(encoding="utf-8"))
                artifacts["alignscore_validation"]["validation"] = verify_validation_artifact(
                    data, _align_identity(artifacts)
                )
            except (OSError, ValueError, RuntimeError, TypeError, KeyError, PackageNotFoundError) as exc:
                artifacts["alignscore_validation"].update(available=False, reason=str(exc))
                reasons.append("invalid_alignscore_fidelity_validation")
        for first, second in (("internal_nli", "evaluation_nli"), ("generator", "offline_judge")):
            if artifacts[first].get("sha256") and artifacts[first].get("sha256") == artifacts[second].get(
                "sha256"
            ):
                reasons.append("independent_evaluator_reuses_pipeline_artifact:" + second)
        reasons.extend(
            "missing_dependency:" + name for name, available in dependencies.items() if not available
        )
        if settings.PIPELINE_MODE != "real":
            reasons.append("pipeline_mode_is_not_real")
        if settings.RETRIEVAL_BACKEND != "semantic":
            reasons.append("semantic_retrieval_not_selected")
        if settings.VERIFIER_BACKEND != "neural":
            reasons.append("neural_verification_not_selected")
        if settings.CLAIM_SUPPORT_INPUT_FORMAT != "minicheck" or settings.CLAIM_SUPPORT_LABEL_INDEX not in {
            None,
            1,
        }:
            reasons.append("native_minicheck_format_or_supported_class_not_selected")
        if settings.EVALUATION_FAITHFULNESS_BACKEND != "alignscore":
            reasons.append("independent_faithfulness_not_selected")
        if not settings.RESEARCH_MEASURE_GPU:
            reasons.append("gpu_measurement_disabled")
        if not settings.EVALUATION_JUDGE_URL or not settings.EVALUATION_JUDGE_MODEL:
            reasons.append("offline_disagreement_judge_not_configured")
        policies = {}
        registered = list(
            TriageModel.objects.filter(is_active=True, training_dataset__split="train").order_by(
                "-created_at"
            )
        )
        for variant in ("full", "generic"):
            model = next(
                (row for row in registered if (row.cv_metrics or {}).get("variant", "full") == variant), None
            )
            policies[variant] = _policy_inventory(model, variant) if model else {"available": False}
            if not policies[variant]["available"]:
                reasons.append("trained_triage_not_registered:" + variant)
        for system in ("edutriage", "B9"):
            if not GateCalibration.objects.filter(
                system_config__key=system, is_active=True, provenance__certified=True
            ).exists():
                reasons.append("certified_gate_missing:" + system)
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
            "registered_policies": policies,
            "datasets": datasets,
            "reasons": reasons,
        }
        self.stdout.write(json.dumps(result, indent=2, allow_nan=False))
        if options["strict"] and reasons:
            raise CommandError("Research prerequisites are incomplete; see reasons above")
