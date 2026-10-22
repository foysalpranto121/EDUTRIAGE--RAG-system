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
import threading
from typing import Any

from django.conf import settings
from edutriage_core.artifacts import (
    ResearchConfigurationError,
    artifact_identity,
    attest_local_server,
    directory_identity,
    pipeline_source_identity,
)
from edutriage_core.generation.client import LlamaClient
from edutriage_core.generation.measurement import MeasuredClient
from edutriage_core.pipeline.ablations import (
    TRIAGE_LLM,
    TRIAGE_RULES,
    ablation_for,
    family_base_key,
    method_family,
)
from edutriage_core.pipeline.common import Runtime
from edutriage_core.retrieval.semantic import document_fingerprint
from edutriage_core.triage.llm import LlmTriagePolicy
from edutriage_core.triage.policy import TriagePolicy
from edutriage_core.verification.checks import build_verifier

logger = logging.getLogger(__name__)

_client: LlamaClient | None = None
_client_signature: tuple | None = None
_verifier: Any = None
_policy: TriagePolicy | None = None
_policy_signature: tuple | None = None
_verifier_signature: tuple | None = None
_policies: dict = {}


def get_client() -> LlamaClient:
    """The shared llama-server client, rebuilt when its settings change."""
    global _client, _client_signature
    signature = (settings.LLM_SERVER_URL, settings.LLM_MODEL, settings.LLM_TIMEOUT, settings.LLM_API_KEY)
    if _client is None or signature != _client_signature:
        _client_signature = signature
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
        settings.CLAIM_SUPPORT_INPUT_FORMAT,
        settings.CLAIM_SUPPORT_LABEL_INDEX,
        str(settings.CLAIM_SUPPORT_SENTENCE_TOKENIZER_PATH),
        settings.SCOPE_SIMILARITY_THRESHOLD,
        settings.VERIFIER_DEVICE,
        settings.VERIFIER_DTYPE,
    )
    if _verifier is None or signature != _verifier_signature:
        scope_encoder = None
        if settings.VERIFIER_BACKEND == "neural" and settings.RETRIEVAL_BACKEND == "semantic":
            from apps.curriculum.retrieval import configured_embedder

            # The scope check uses the same embedding model as retrieval; share one loaded copy.
            try:
                scope_encoder = configured_embedder()
            except Exception:  # the verifier loads (or refuses) its own encoder below
                scope_encoder = None
        _verifier, backend = build_verifier(
            settings.VERIFIER_BACKEND,
            model_dir=str(settings.VERIFIER_MODEL_DIR),
            strict=strict,
            scope_model_path=str(settings.EMBEDDING_MODEL_PATH),
            scope_nlp_model_path=str(settings.SCOPE_NLP_MODEL_PATH),
            scope_threshold=settings.SCOPE_SIMILARITY_THRESHOLD,
            claim_support_label_index=settings.CLAIM_SUPPORT_LABEL_INDEX,
            claim_support_input_format=settings.CLAIM_SUPPORT_INPUT_FORMAT,
            claim_support_sentence_tokenizer_path=str(settings.CLAIM_SUPPORT_SENTENCE_TOKENIZER_PATH),
            device=settings.VERIFIER_DEVICE,
            dtype=settings.VERIFIER_DTYPE,
            scope_encoder=scope_encoder,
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


def get_policy(system_key: str = "edutriage") -> TriagePolicy:
    """The active triage policy.

    The trained policy wins when one is registered and its file is readable;
    otherwise the rule-based policy runs, which is also the ablation.
    """
    variant = "generic" if system_key == "B9" else "full"
    path = _registered_policy_path(system_key)
    if path:
        from pathlib import Path

        artifact = Path(path)
        stat = artifact.stat() if artifact.is_file() else None
        signature = (path, stat.st_size, stat.st_mtime_ns) if stat else (path, None)
    else:
        signature = None
    cached = _policies.get(variant)
    if cached and cached[0] == signature:
        return cached[1]
    if path:
        try:
            policy = TriagePolicy.load(path)
            if policy.provenance().get("variant", "full") != variant:
                raise ValueError("Registered policy variant does not match this system")
            _policies[variant] = (signature, policy)
            return policy
        except (OSError, ValueError) as exc:
            logger.warning("The triage policy at %s could not be loaded (%s); using the rules.", path, exc)

    policy = TriagePolicy.rule_based(variant=variant)
    _policies[variant] = (signature, policy)
    return policy


def _registered_policy_path(system_key: str = "edutriage") -> str | None:
    """The file of the active TriageModel, when there is one."""
    try:
        from apps.research.models import TriageModel

        variant = "generic" if system_key == "B9" else "full"
        model = next(
            (
                row
                for row in TriageModel.objects.filter(is_active=True).order_by("-created_at")
                if (row.cv_metrics or {}).get("variant", "full") == variant
            ),
            None,
        )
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


def _router_identity(identity: dict) -> dict:
    """Ignore only settings B7 never consumes and the TRAIN replay switch."""
    unused = {
        "policy_sha256",
        "calibrator_sha256",
        "verifier_artifacts",
        "scope_threshold",
        "adaptive_router_sha256",
    }
    comparable = {key: value for key, value in identity.items() if key not in unused}
    comparable["algorithm_params"] = {
        key: value
        for key, value in comparable.get("algorithm_params", {}).items()
        if key != "router_collection"
    }
    return comparable


#: Run flags say how a run executes, not what the method is.
_RUN_FLAGS = frozenset({"research_strict", "research_purpose"})

#: ``dev`` runs the ablations of proposal section 7.2 on the development split.
RESEARCH_PURPOSES = frozenset({"train", "platt_fit", "gate_calibration", "dev", "test"})


#: corpus id -> (change signature, content hash).  Hashing a corpus means loading every chunk
#: (about 2 s for 21,000 chunks), which every question of every system would otherwise repeat.
_corpus_hashes: dict[int, tuple[tuple, str]] = {}


def _corpus_signature(corpus_version_id: int) -> tuple:
    """Cheap signals that change whenever a corpus's documents can have changed."""
    from apps.curriculum.models import Chunk, CorpusVersion
    from apps.curriculum.retrieval import index_path_for

    corpus = CorpusVersion.objects.get(pk=corpus_version_id)
    artifact = index_path_for(corpus_version_id)
    stat = artifact.stat() if artifact.is_file() else None
    return (
        corpus.status,
        str(corpus.built_at),
        corpus.held_out_lessons.count(),
        tuple(sorted(corpus.textbooks.values_list("pk", flat=True))),
        Chunk.objects.filter(lesson__chapter__textbook__in=corpus.textbooks.all()).count(),
        (stat.st_size, stat.st_mtime_ns) if stat else None,
    )


def _corpus_content_sha256(corpus_version_id: int) -> str:
    from apps.curriculum.retrieval import corpus_documents

    signature = _corpus_signature(corpus_version_id)
    cached = _corpus_hashes.get(corpus_version_id)
    if cached is not None and cached[0] == signature:
        return cached[1]
    digest = document_fingerprint(corpus_documents(corpus_version_id))
    _corpus_hashes[corpus_version_id] = (signature, digest)
    return digest


def _system_params(system_key: str) -> dict[str, Any]:
    """A system configuration's stored parameters."""
    try:
        from apps.research.models import SystemConfig

        system = SystemConfig.objects.filter(key=system_key).first()
    except Exception:  # pragma: no cover - the table may not exist yet
        return {}
    return dict(system.params or {}) if system is not None else {}


#: Concurrent runs share the models and caches that building a runtime fills, so building
#: is serialized (it takes milliseconds once the models are loaded); answering is not.
_BUILD_LOCK = threading.RLock()


def build_runtime(**kwargs: Any) -> Runtime:
    """Build the runtime for one run; see ``_build_runtime`` for the arguments."""
    with _BUILD_LOCK:
        return _build_runtime(**kwargs)


def _build_runtime(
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

    EduTriage and its ablations form one method family.  An ablation inherits
    the base system's parameters, trained triage policy, reliability
    calibrator and certified gate, and changes only the part it removes.  Its
    research checks compare the inherited stack (``family_identity``) with
    the stack the calibrator and the gate were fitted on.
    """
    params = params or {}
    family = method_family(system_key)
    ablation = ablation_for(system_key)
    base_key = family_base_key(system_key)
    base_params = params
    if ablation is not None:
        run_flags = {key: value for key, value in params.items() if key in _RUN_FLAGS}
        base_params = {**_system_params(base_key), **run_flags}
        params = {**_system_params(base_key), **params}
        if ablation.budget is not None:
            params["budget"] = ablation.budget
    strict = bool(settings.RESEARCH_STRICT or params.get("research_strict", False))
    purpose = params.get("research_purpose", "test")
    if purpose not in RESEARCH_PURPOSES:
        raise ResearchConfigurationError("Unknown research_purpose")
    if strict and "lambda_hat" in params:
        raise ResearchConfigurationError(
            "Research thresholds must come from the certified calibration, not params"
        )
    if family is not None:
        verifier, backend = get_verifier(strict=strict)
    else:
        # B1-B8 use their own generator-based feedback, not our neural verifier.
        # Do not load several unused large checkpoints into laptop RAM.
        verifier, backend = build_verifier("lexical")
    documents = documents or []
    if hasattr(verifier, "for_scope"):
        scope_index = None
        embedding_sha, nlp_sha = getattr(verifier, "scope_models", (None, None))
        if corpus_version_id and embedding_sha and nlp_sha:
            from apps.curriculum.retrieval import load_scope_index

            scope_index = load_scope_index(corpus_version_id, embedding_sha, nlp_sha)
        verifier = verifier.for_scope([doc.text for doc in documents], scope_index=scope_index)
    client = MeasuredClient(get_client(), seed=seed)
    trained_policy = get_policy(base_key)
    trained_policy_info = (
        trained_policy.provenance() if hasattr(trained_policy, "provenance") else {"model_type": "rules"}
    )
    policy = trained_policy
    if ablation is not None and ablation.triage == TRIAGE_RULES:
        policy = TriagePolicy.rule_based(variant="full")
    elif ablation is not None and ablation.triage == TRIAGE_LLM:
        policy = LlmTriagePolicy(client, fallback=TriagePolicy.rule_based(variant="full"), strict=strict)
    policy_info = policy.provenance() if hasattr(policy, "provenance") else {"model_type": "rules"}
    calibrator = None
    calibrator_path = (
        settings.GENERIC_RELIABILITY_CALIBRATOR_PATH
        if family == "generic"
        else settings.RELIABILITY_CALIBRATOR_PATH
    )
    calibrator_artifact = artifact_identity(calibrator_path)
    if calibrator_artifact["available"] and family is not None:
        from edutriage_core.gate.reliability import load_calibrator

        calibrator = load_calibrator(calibrator_path)
        if strict and calibrator.get("variant", "full") != family:
            raise ResearchConfigurationError("Use a separate matching-variant reliability calibrator")
    generator_artifact = artifact_identity(settings.GENERATOR_MODEL_PATH)
    if strict and not generator_artifact["available"]:
        raise ResearchConfigurationError("GENERATOR_MODEL_PATH must identify the local GGUF artifact")
    generator_server = attest_local_server(get_client(), settings.GENERATOR_MODEL_PATH) if strict else {}
    if strict and family is not None:
        # Every family member needs the trained policy: the triage ablations do
        # not run it, but their inherited identity is the one it was fitted with.
        if purpose != "train" and trained_policy_info.get("model_type") != "lightgbm_multiclass":
            raise ResearchConfigurationError("A registered trained LightGBM triage policy is required")
        training = trained_policy_info.get("training", {})
        required_method = "counterfactual_all_repairs"
        if purpose != "train" and (
            training.get("split") != "train"
            or training.get("label_method") != required_method
            or training.get("missing_actions", ["unattested"])
            or trained_policy_info.get("cv_metrics", {}).get("n_folds") != 5
        ):
            raise ResearchConfigurationError(
                "The policy needs every variant-specific counterfactual label and grouped five-fold CV"
            )
        if purpose in {"gate_calibration", "dev", "test"} and calibrator is None:
            raise ResearchConfigurationError("A fitted reliability calibrator is required")
    from apps.curriculum.retrieval import configured_retriever

    retriever = (
        configured_retriever(documents, strict=strict, corpus_version_id=corpus_version_id)
        if system_key != "B1"
        else None
    )
    corpus_hash = document_fingerprint(documents)
    if corpus_version_id:
        from apps.curriculum.retrieval import read_index_artifact

        corpus_hash = _corpus_content_sha256(corpus_version_id)
        artifact = read_index_artifact(corpus_version_id)
        if strict and (not artifact or artifact.get("content_sha256") != corpus_hash):
            raise ResearchConfigurationError("Freeze/rebuild the corpus index before a research run")
    verifier_info = verifier.provenance() if hasattr(verifier, "provenance") else {}
    retrieval_info = retriever.provenance() if retriever else {}
    evaluation_identity = (
        {
            "protocol": "normalized_exact_independent_nli_llm_disagreement_alignscore_v2",
            "nli": directory_identity(settings.EVALUATION_NLI_MODEL_DIR).get("sha256"),
            "faithfulness_checkpoint": artifact_identity(settings.EVALUATION_ALIGN_CHECKPOINT).get("sha256"),
            "faithfulness_base": directory_identity(settings.EVALUATION_ALIGN_BASE_MODEL).get("sha256"),
            "faithfulness_validation": artifact_identity(settings.EVALUATION_ALIGN_VALIDATION_PATH).get(
                "sha256"
            ),
            "sentence_tokenizer": directory_identity(settings.EVALUATION_SENTENCE_TOKENIZER_PATH).get(
                "sha256"
            ),
            "offline_judge": artifact_identity(settings.EVALUATION_JUDGE_MODEL_PATH).get("sha256"),
            "offline_judge_alias": settings.EVALUATION_JUDGE_MODEL,
        }
        if strict
        else None
    )
    implementation_sha256 = pipeline_source_identity()

    def configuration(key: str, run_params: dict[str, Any], policy_sha256: str | None) -> dict[str, Any]:
        """The frozen model stack and parameters of one system configuration."""
        return {
            "system_key": key,
            "generator_sha256": generator_artifact.get("sha256"),
            "generator_model": settings.LLM_MODEL,
            "corpus_version_id": corpus_version_id,
            "corpus_content_sha256": corpus_hash,
            "policy_sha256": policy_sha256,
            "calibrator_sha256": calibrator_artifact.get("sha256"),
            "verifier_artifacts": verifier_info.get("model_artifacts", {}),
            "claim_support_protocol": verifier_info.get("claim_support", {}),
            "verifier_precision": verifier_info.get("dtype"),
            "pipeline_implementation_sha256": implementation_sha256,
            "embedding_sha256": (retrieval_info.get("embedding") or {}).get("model_sha256"),
            "reranker_sha256": (retrieval_info.get("reranker") or {}).get("model_sha256"),
            "scope_threshold": settings.SCOPE_SIMILARITY_THRESHOLD,
            "top_k": int(run_params.get("top_k", settings.PIPELINE_TOP_K)),
            "budget": int(run_params.get("budget", settings.REPAIR_BUDGET)),
            "answer_options_shown": settings.GENERATION_SHOW_ANSWER_OPTIONS,
            "candidate_k": settings.RETRIEVAL_CANDIDATE_K,
            "rrf_k": settings.RETRIEVAL_RRF_K,
            "algorithm_params": {
                k: v
                for k, v in run_params.items()
                if k not in {"research_strict", "research_purpose", "lambda_hat", "alpha"}
            },
            "evaluation": evaluation_identity,
        }

    identity = configuration(system_key, params, policy_info.get("artifact_sha256"))
    family_identity = (
        configuration(base_key, base_params, trained_policy_info.get("artifact_sha256"))
        if ablation is not None
        else identity
    )
    router = None
    if system_key == "B7":
        from edutriage_core.baselines.routing import LearnedRouter

        collecting_router = purpose == "train" and params.get("router_collection") is True
        if settings.ADAPTIVE_ROUTER_PATH.is_file() and not collecting_router:
            router = LearnedRouter.load(settings.ADAPTIVE_ROUTER_PATH)
        elif strict and not collecting_router:
            raise ResearchConfigurationError("B7 requires a trained question-only Adaptive-RAG router")
        if router is not None:
            source = router.provenance().get("training", {}).get("source", {})
            trained_identity = source.get("configuration_identity", {})
            if strict and (
                not trained_identity or _router_identity(trained_identity) != _router_identity(identity)
            ):
                raise ResearchConfigurationError(
                    "B7 router was trained with different or unattested models/corpus"
                )
            identity["adaptive_router_sha256"] = router.provenance().get("artifact_sha256")
    calibration = active_gate(base_key) if family is not None else None
    alpha = float(params.get("alpha", settings.GATE_ALPHA))
    if strict and family is not None and purpose in {"gate_calibration", "dev", "test"}:
        fit_identity = (calibrator or {}).get("fit", {}).get("source", {}).get("configuration_identity", {})

        def comparable(row):
            return {key: value for key, value in row.items() if key != "calibrator_sha256"}

        if not fit_identity or comparable(fit_identity) != comparable(family_identity):
            raise ResearchConfigurationError(
                "The fitted Platt artifact belongs to different or unattested models/corpus"
            )
    uses_gate = ablation is None or ablation.variant.gate
    if strict and family is not None and purpose in {"dev", "test"} and uses_gate:
        from apps.research.protocol import validate_active_gate

        validate_active_gate(calibration, family_identity, alpha=alpha)
    threshold = float(params.get("lambda_hat", get_lambda_hat(base_key)))
    if strict and purpose not in {"dev", "test"}:
        threshold = 0.0
    return Runtime(
        client=client,
        verifier=verifier,
        policy=policy,
        show_answer_options=settings.GENERATION_SHOW_ANSWER_OPTIONS,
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
                "variant": (calibrator or {}).get("variant", "full"),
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
            "ablation": (
                {
                    "key": ablation.key,
                    "label": ablation.label,
                    "removes": ablation.removes,
                    "triage": ablation.triage,
                    "budget": ablation.budget,
                    "variant": ablation.variant.name,
                    "base_system_key": base_key,
                    "family_identity": family_identity,
                    "inherited_triage_policy": trained_policy_info,
                    "gate_certified_for": base_key,
                }
                if ablation is not None
                else None
            ),
        },
        router=router,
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
    global _client, _client_signature, _verifier, _policy, _policy_signature, _verifier_signature
    _client = _client_signature = None
    _verifier = None
    _policy = None
    _policy_signature = _verifier_signature = None
    _policies.clear()
    _corpus_hashes.clear()
