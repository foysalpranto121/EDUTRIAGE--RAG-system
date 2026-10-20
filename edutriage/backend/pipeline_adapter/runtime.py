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

from edutriage_core.generation.client import LlamaClient
from edutriage_core.pipeline.common import Runtime
from edutriage_core.triage.policy import TriagePolicy
from edutriage_core.verification.checks import build_verifier

logger = logging.getLogger(__name__)

_client: LlamaClient | None = None
_verifier: Any = None
_policy: TriagePolicy | None = None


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


def get_verifier() -> tuple[Any, str]:
    """The shared verifier and the backend it actually uses."""
    global _verifier
    if _verifier is None:
        _verifier, backend = build_verifier(
            settings.VERIFIER_BACKEND,
            model_dir=str(settings.VERIFIER_MODEL_DIR),
        )
        if settings.VERIFIER_BACKEND != backend:
            logger.warning(
                "The %s verifier backend is not available; using the %s backend instead.",
                settings.VERIFIER_BACKEND,
                backend,
            )
        return _verifier, backend
    from edutriage_core.verification.checks import VerifierFacade

    return _verifier, getattr(_verifier, "backend_name", settings.VERIFIER_BACKEND)


def get_policy() -> TriagePolicy:
    """The active triage policy.

    The trained policy wins when one is registered and its file is readable;
    otherwise the rule-based policy runs, which is also the ablation.
    """
    global _policy
    if _policy is not None:
        return _policy

    path = _registered_policy_path()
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
) -> Runtime:
    """Build the runtime for one run.

    ``params`` are the system configuration's parameters, which override the
    defaults: ``budget`` (B), ``alpha``, ``lambda_hat``, ``top_k``.
    """
    params = params or {}
    verifier, backend = get_verifier()
    return Runtime(
        client=get_client(),
        verifier=verifier,
        policy=get_policy(),
        lambda_hat=float(params.get("lambda_hat", get_lambda_hat(system_key))),
        alpha=float(params.get("alpha", settings.GATE_ALPHA)),
        budget=int(params.get("budget", settings.REPAIR_BUDGET)),
        top_k=int(params.get("top_k", settings.PIPELINE_TOP_K)),
        glossary=get_glossary(textbook_id),
        verifier_backend=backend,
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
    global _client, _verifier, _policy
    _client = None
    _verifier = None
    _policy = None
