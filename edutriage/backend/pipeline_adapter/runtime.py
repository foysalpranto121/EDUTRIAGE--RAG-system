"""
Builds the real pipeline's runtime from the Django configuration.

The research core is deliberately free of Django, so the pieces that need the
database - the triage policy file, the calibrated release threshold, the
textbook's glossary - are resolved here and handed over as a plain
:class:`Runtime`.

This module is the only place that knows both sides.
"""

from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from edutriage_core.artifacts import ResearchConfigurationError, artifact_identity, attest_local_server
from edutriage_core.generation.client import LlamaClient
from edutriage_core.generation.measurement import MeasuredClient
from edutriage_core.pipeline.common import Runtime
from edutriage_core.triage.policy import TriagePolicy
from edutriage_core.verification.checks import build_verifier

logger = logging.getLogger(__name__)

_client: LlamaClient | None = None
_verifier: Any = None
_policy: TriagePolicy | None = None
_policy_signature: tuple | None = None
_verifier_signature: tuple | None = None


def get_client() -> LlamaClient:
    """The shared llama-server client."""
    global _client
    if _client is None:
        _client = LlamaClient(
            base_url=settings.LLM_SERVER_URL,
            model=settings.LLM_MODEL,
            timeout=settings.LLM_TIMEOUT,
            api_key=settings.LLM_API_KEY or None,
        )
    return _client


def get_verifier(strict: bool = False) -> tuple[Any, str]:
    """The shared verifier and the backend it actually uses."""
    global _verifier, _verifier_signature
    signature = (
        settings.VERIFIER_BACKEND,
        str(settings.VERIFIER_MODEL_DIR),
        strict,
        str(settings.EMBEDDING_MODEL_PATH),
        str(settings.SCOPE_NLP_MODEL_PATH),
    )
    if _verifier is None or signature != _verifier_signature:
        _verifier, backend = build_verifier(
            settings.VERIFIER_BACKEND,
            model_dir=str(settings.VERIFIER_MODEL_DIR),
            strict=strict,
            scope_model_path=str(settings.EMBEDDING_MODEL_PATH),
            scope_nlp_model_path=str(settings.SCOPE_NLP_MODEL_PATH),
            scope_threshold=settings.SCOPE_SIMILARITY_THRESHOLD,
            claim_support_label_index=settings.CLAIM_SUPPORT_LABEL_INDEX,
        )
        _verifier_signature = signature
        if settings.VERIFIER_BACKEND != backend:
            logger.warning(
                "The %s verifier backend is not available; using the %s backend instead.",
                settings.VERIFIER_BACKEND,
                backend,
            )
        return _verifier, backend

    return _verifier, getattr(_verifier, "backend_name", settings.VERIFIER_BACKEND)


def get_policy() -> TriagePolicy:
    """The active triage policy.

    The trained policy wins when one is registered and its file is readable;
    otherwise the rule-based policy runs, which is also the ablation.
    """
    global _policy, _policy_signature
    path = _registered_policy_path()
    if path:
        from pathlib import Path

        artifact = Path(path)
        stat = artifact.stat() if artifact.is_file() else None
        signature = (path, stat.st_size, stat.st_mtime_ns) if stat else (path, None)
    else:
        signature = None
    if _policy is not None and _policy_signature == signature:
        return _policy
    _policy_signature = signature
    if path:
        try:
            _policy = TriagePolicy.load(path)
            return _policy
        except (OSError, ValueError) as exc:
            logger.warning("The triage policy at %s could not be loaded (%s); using the rules.", path, exc)

    _policy = TriagePolicy.rule_based()
    return _policy


def _registered_policy_path() -> str | None:
    """The file of the active TriageModel, when there is one."""
    try:
        from apps.research.models import TriageModel

        model = TriageModel.objects.filter(is_active=True).order_by("-created_at").first()
    except Exception:  # pragma: no cover - the table may not exist yet
        return None
    if model is None or not model.file_path:
        return None
    return model.file_path


def get_lambda_hat(system_key: str) -> float:
    """The calibrated release threshold for a system, or the configured default."""
    try:
        from apps.research.models import GateCalibration, SystemConfig

        system = SystemConfig.objects.filter(key=system_key).first()
        if system is not None:
            calibration = (
                GateCalibration.objects.filter(system_config=system, is_active=True)
                .order_by("-computed_at")
                .first()
            )
            if calibration is not None:
                return float(calibration.lambda_hat)
    except Exception:  # pragma: no cover - the table may not exist yet
        pass
    return float(settings.GATE_LAMBDA_HAT)


def active_gate(system_key: str):
    from apps.research.models import GateCalibration

    return (
        GateCalibration.objects.filter(system_config__key=system_key, is_active=True)
        .order_by("-computed_at")
        .first()
    )


def get_glossary(textbook_id: int | None) -> dict[str, str]:
    """The textbook's glossary: term -> definition."""
    if not textbook_id:
        return {}
    try:
        from apps.curriculum.models import Textbook

        textbook = Textbook.objects.filter(pk=textbook_id).first()
        if textbook is None:
            return {}
        return {term.term: term.definition for term in textbook.glossary_terms.all()}
    except Exception:  # pragma: no cover - the table may not exist yet
        return {}


def build_runtime(
    *,
    system_key: str = "edutriage",
    params: dict[str, Any] | None = None,
    textbook_id: int | None = None,
    documents: list | None = None,
    seed: int = 42,
    corpus_version_id: int | None = None,
) -> Runtime:
    """Build the runtime for one run.

    ``params`` are the system configuration's parameters, which override the
    defaults: ``budget`` (B), ``alpha``, ``lambda_hat``, ``top_k``.
    """
    params = params or {}
    strict = bool(settings.RESEARCH_STRICT or params.get("research_strict", False))
    purpose = params.get("research_purpose", "test")
    if purpose not in {"train", "platt_fit", "gate_calibration", "test"}:
        raise ResearchConfigurationError("Unknown research_purpose")
    if strict and "lambda_hat" in params:
        raise ResearchConfigurationError(
            "Research thresholds must come from the certified calibration, not params"
        )
    verifier, backend = get_verifier(strict=strict and system_key in {"edutriage", "B9"})
    documents = documents or []
    if hasattr(verifier, "for_scope"):
        verifier = verifier.for_scope([doc.text for doc in documents])
    policy = get_policy()
    policy_info = policy.provenance() if hasattr(policy, "provenance") else {"model_type": "rules"}
    calibrator = None
    calibrator_artifact = artifact_identity(settings.RELIABILITY_CALIBRATOR_PATH)
    if calibrator_artifact["available"]:
        from edutriage_core.gate.reliability import load_calibrator

        calibrator = load_calibrator(settings.RELIABILITY_CALIBRATOR_PATH)
    generator_artifact = artifact_identity(settings.GENERATOR_MODEL_PATH)
    if strict and not generator_artifact["available"]:
        raise ResearchConfigurationError("GENERATOR_MODEL_PATH must identify the local GGUF artifact")
    generator_server = attest_local_server(get_client(), settings.GENERATOR_MODEL_PATH) if strict else {}
    if strict and system_key in {"edutriage", "B9"}:
        if purpose != "train" and policy_info.get("model_type") != "lightgbm_multiclass":
            raise ResearchConfigurationError("A registered trained LightGBM triage policy is required")
        training = policy_info.get("training", {})
        if purpose != "train" and (
            training.get("split") != "train"
            or training.get("label_method") != "counterfactual_all_repairs"
            or training.get("missing_actions", ["unattested"])
            or policy_info.get("cv_metrics", {}).get("n_folds") != 5
        ):
            raise ResearchConfigurationError(
                "The policy needs all eight counterfactual labels and grouped five-fold CV"
            )
        if purpose in {"gate_calibration", "test"} and calibrator is None:
            raise ResearchConfigurationError("A fitted reliability calibrator is required")
    from apps.curriculum.retrieval import configured_retriever

    retriever = configured_retriever(documents, strict=strict) if system_key != "B1" else None
    from edutriage_core.retrieval.semantic import document_fingerprint

    corpus_hash = document_fingerprint(documents)
    if corpus_version_id:
        from apps.curriculum.retrieval import corpus_documents, read_index_artifact

        corpus_hash = document_fingerprint(corpus_documents(corpus_version_id))
        artifact = read_index_artifact(corpus_version_id)
        if strict and (not artifact or artifact.get("content_sha256") != corpus_hash):
            raise ResearchConfigurationError("Freeze/rebuild the corpus index before a research run")
    verifier_info = verifier.provenance() if hasattr(verifier, "provenance") else {}
    retrieval_info = retriever.provenance() if retriever else {}
    identity = {
        "system_key": system_key,
        "generator_sha256": generator_artifact.get("sha256"),
        "generator_model": settings.LLM_MODEL,
        "corpus_version_id": corpus_version_id,
        "corpus_content_sha256": corpus_hash,
        "policy_sha256": policy_info.get("artifact_sha256"),
        "calibrator_sha256": calibrator_artifact.get("sha256"),
        "verifier_artifacts": verifier_info.get("model_artifacts", {}),
        "embedding_sha256": (retrieval_info.get("embedding") or {}).get("model_sha256"),
        "reranker_sha256": (retrieval_info.get("reranker") or {}).get("model_sha256"),
        "scope_threshold": settings.SCOPE_SIMILARITY_THRESHOLD,
        "top_k": int(params.get("top_k", settings.PIPELINE_TOP_K)),
        "budget": int(params.get("budget", settings.REPAIR_BUDGET)),
        "candidate_k": settings.RETRIEVAL_CANDIDATE_K,
        "rrf_k": settings.RETRIEVAL_RRF_K,
        "algorithm_params": {
            k: v
            for k, v in params.items()
            if k not in {"research_strict", "research_purpose", "lambda_hat", "alpha"}
        },
    }
    calibration = active_gate(system_key) if system_key in {"edutriage", "B9"} else None
    alpha = float(params.get("alpha", settings.GATE_ALPHA))
    if strict and system_key in {"edutriage", "B9"} and purpose in {"gate_calibration", "test"}:
        fit_identity = (calibrator or {}).get("fit", {}).get("source", {}).get("configuration_identity", {})

        def comparable(row):
            return {key: value for key, value in row.items() if key != "calibrator_sha256"}

        if not fit_identity or comparable(fit_identity) != comparable(identity):
            raise ResearchConfigurationError(
                "The fitted Platt artifact belongs to different or unattested models/corpus"
            )
    if strict and system_key in {"edutriage", "B9"} and purpose == "test":
        from apps.research.protocol import validate_active_gate

        validate_active_gate(calibration, identity, alpha=alpha)
    threshold = float(params.get("lambda_hat", get_lambda_hat(system_key)))
    if strict and purpose != "test":
        threshold = 0.0
    return Runtime(
        client=MeasuredClient(get_client(), seed=seed),
        verifier=verifier,
        policy=policy,
        lambda_hat=threshold,
        alpha=alpha,
        budget=int(params.get("budget", settings.REPAIR_BUDGET)),
        top_k=int(params.get("top_k", settings.PIPELINE_TOP_K)),
        glossary=get_glossary(textbook_id),
        verifier_backend=backend,
        retriever=retriever,
        seed=seed,
        strict_research=strict,
        calibrator=calibrator,
        provenance={
            "pipeline_mode": "real",
            "system_key": system_key,
            "research_strict": strict,
            "research_purpose": purpose,
            "configuration_identity": identity,
            "generator_artifact": generator_artifact,
            "generator_server": generator_server,
            "triage_policy": policy_info,
            "reliability_calibrator": {
                **calibrator_artifact,
                "fit": (calibrator or {}).get("fit"),
                "kind": (calibrator or {}).get("model_type"),
            },
            "gate_calibration": (
                {
                    "id": calibration.id,
                    "lambda_hat": calibration.lambda_hat,
                    "alpha": calibration.alpha,
                    **calibration.provenance,
                }
                if calibration
                else None
            ),
            "params": dict(params),
        },
    )


def generator_status() -> dict[str, Any]:
    """The generator server's state, for the health page."""
    client = get_client()
    status = client.health()
    info = client.model_info()
    return {
        "status": "online" if status.get("status") == "ok" else "offline",
        "detail": status.get("detail", ""),
        "model": info.name,
        "base_url": settings.LLM_SERVER_URL,
        "latency_ms": status.get("latency_ms", 0),
    }


def reset_cache() -> None:
    """Forget the cached client, verifier and policy (used by the tests)."""
    global _client, _verifier, _policy, _policy_signature, _verifier_signature
    _client = None
    _verifier = None
    _policy = None
    _policy_signature = _verifier_signature = None
