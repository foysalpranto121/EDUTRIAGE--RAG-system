"""Frozen research protocol identities and finite-sample gate certification."""

from __future__ import annotations

import hashlib
import json
import math

from django.db import transaction
from edutriage_core.artifacts import ResearchConfigurationError
from edutriage_core.gate.release import lambda_hat_from_reliability


def canonical_hash(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def configuration_identity(provenance: dict) -> dict:
    """Exclude learner scope, seed and gate threshold; retain the actual model stack."""
    return provenance.get("configuration_identity", {})


def certify_gate(experiment, dataset, *, alpha: float, strict: bool = False):
    """Use uncensored candidates, never labels censored by the existing gate.

    The loss is the joint harmful-release event over ALL calibration questions,
    not conditional error among released answers. Platt fitting and this CRC
    stage must use disjoint item/source groups.
    """
    from .models import Dataset, GateCalibration, ItemResult

    datasets = list(dataset) if isinstance(dataset, (list, tuple)) else [dataset]
    if not datasets or any(row.split != Dataset.Split.CALIBRATION for row in datasets):
        raise ValueError("Gate fitting requires a calibration split")
    dataset = datasets[0]
    dataset_ids = {row.pk for row in datasets}
    if len(dataset_ids) != len(datasets) or not dataset_ids <= set(
        experiment.datasets.values_list("pk", flat=True)
    ):
        raise ValueError("Supply distinct calibration datasets attached to the source experiment")
    dataset_hashes = {row.pk: row.content_sha256 for row in datasets}
    results = list(
        ItemResult.objects.filter(
            experiment=experiment, dataset_item__dataset_id__in=dataset_ids
        ).select_related("pipeline_run", "dataset_item")
    )
    if not results or len(results) != sum(row.items.count() for row in datasets):
        raise ValueError("The source experiment must contain every calibration item")
    rows, identities, fit_sources = [], [], []
    item_ids = [row.dataset_item_id for row in results]
    groups = {str(row.dataset_item.metadata.get("group_key", "")) for row in results}
    reasons = []
    if any(not row.content_sha256 for row in datasets):
        reasons.append("dataset_content_hash_missing")
    for result in results:
        provenance = result.pipeline_run.runtime_provenance if result.pipeline_run_id else {}
        recorded_dataset = provenance.get("dataset_snapshot", {})
        if (
            provenance.get("research_purpose") != "gate_calibration"
            or recorded_dataset.get("split") != "calibration"
            or recorded_dataset.get("content_sha256") != dataset_hashes[result.dataset_item.dataset_id]
        ):
            reasons.append("source_run_not_frozen_gate_calibration")
        identity = configuration_identity(provenance)
        identities.append(identity)
        candidate = provenance.get("candidate_evaluation", {})
        if candidate.get("intrinsic_deferral") is True:
            rows.append((0.0, False))
        elif (
            candidate.get("independent") is True
            and isinstance(candidate.get("harmful"), bool)
            and candidate.get("reliability") is not None
        ):
            rows.append((float(candidate["reliability"]), candidate["harmful"]))
        else:
            reasons.append("independent_uncensored_candidate_labels_missing")
            rows.append((float(result.reliability or 0), bool(result.is_harmful)))
        fit = provenance.get("reliability_calibrator", {}).get("fit") or {}
        fit_sources.append(fit)
    fingerprints = {canonical_hash(identity) for identity in identities}
    if len(fingerprints) != 1 or not all(identities):
        reasons.append("frozen_configuration_identity_missing_or_mixed")
    if "" in groups:
        reasons.append("source_groups_missing")
    for fit in fit_sources:
        source = fit.get("source", {})
        if (
            dataset_ids & set(source.get("dataset_ids", []))
            or set(item_ids) & set(source.get("item_ids", []))
            or groups & set(fit.get("groups", []))
        ):
            reasons.append("platt_fit_and_crc_calibration_overlap")
        if not fit or fit.get("purpose") != "platt_fit":
            reasons.append("fitted_platt_provenance_missing")
    threshold, n = lambda_hat_from_reliability(
        [score for score, _ in rows], [harmful for _, harmful in rows], alpha
    )
    harmful_releases = sum(harmful and score >= threshold for score, harmful in rows)
    bound = (harmful_releases + 1) / (n + 1)
    if bound > alpha + 1e-12:
        reasons.append("insufficient_samples_for_finite_sample_bound")
    if strict and reasons:
        raise ResearchConfigurationError("Gate not certified: " + ", ".join(sorted(set(reasons))))
    provenance = {
        "method": "joint_harm_crc_v1",
        "source_experiment_id": str(experiment.id),
        "configuration_identity": identities[0] if len(fingerprints) == 1 else {},
        "dataset_id": dataset.id,
        "dataset_ids": sorted(dataset_ids),
        "dataset_hashes": dataset_hashes,
        "dataset_split": dataset.split,
        "dataset_sha256": dataset.content_sha256,
        "item_ids": item_ids,
        "source_groups": sorted(groups),
        "n": n,
        "harmful_releases": harmful_releases,
        "empirical_joint_risk": harmful_releases / n,
        "corrected_risk_bound": bound,
        "alpha": alpha,
        "certified": not reasons,
        "reasons": sorted(set(reasons)),
        "loss": "1[reliability >= threshold AND uncensored_candidate_harmful]",
        "platt_crc_disjoint": "platt_fit_and_crc_calibration_overlap" not in reasons,
    }
    # Preserve development records for API/UI testing, but never activate an
    # uncertified record for strict inference.
    with transaction.atomic():
        GateCalibration.objects.filter(system_config=experiment.system_config, is_active=True).update(
            is_active=False
        )
        return GateCalibration.objects.create(
            system_config=experiment.system_config,
            calibration_dataset=dataset,
            alpha=alpha,
            lambda_hat=threshold,
            n=n,
            provenance=provenance,
            is_active=True,
        )


def validate_active_gate(calibration, identity: dict, *, alpha: float) -> None:
    if calibration is None:
        raise ResearchConfigurationError("A certified active gate calibration is required")
    proof = calibration.provenance or {}
    if (
        not proof.get("certified")
        or proof.get("method") != "joint_harm_crc_v1"
        or not proof.get("platt_crc_disjoint")
    ):
        raise ResearchConfigurationError("The active gate has no independent finite-sample certificate")
    if proof.get("configuration_identity") != identity:
        raise ResearchConfigurationError("Models, corpus or parameters changed since gate calibration")
    if not math.isclose(calibration.alpha, alpha, abs_tol=1e-12):
        raise ResearchConfigurationError("Configured alpha differs from the certified gate target")
    if proof.get("corrected_risk_bound", 1.0) > alpha + 1e-12:
        raise ResearchConfigurationError("The active gate does not satisfy its corrected risk bound")
