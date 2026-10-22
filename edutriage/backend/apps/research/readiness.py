"""Assess recorded execution, never upgrade old runs using today's settings."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Readiness:
    research_ready: bool
    reasons: tuple[str, ...]
    provenance: dict

    def as_dict(self):
        return {
            "status": "research_ready" if self.research_ready else "development_only",
            "research_ready": self.research_ready,
            "reasons": list(self.reasons),
            **self.provenance,
        }


def assess_experiment(experiment, *, judge_sources=()) -> Readiness:
    """Whether every persisted run of an experiment is eligible research evidence.

    ``evidence_scope`` is ``"test"`` for the main comparisons and ``"dev"`` for
    the ablation study (proposal section 7.2), which runs on the development
    split.  Dev evidence can never stand in for a test result.
    """
    from edutriage_core.pipeline.ablations import ablation_for, method_family

    from .models import ItemResult
    from .protocol import canonical_hash

    results = list(
        ItemResult.objects.filter(experiment=experiment).select_related("pipeline_run", "dataset_item")
    )
    snapshots = [
        (result.pipeline_run.runtime_provenance or {}) if result.pipeline_run_id else {} for result in results
    ]
    reasons = set()
    key = experiment.system_config.key
    family = method_family(key)
    ablation = ablation_for(key)
    evidence_scope = (
        "dev" if snapshots and all(row.get("research_purpose") == "dev" for row in snapshots) else "test"
    )
    if key == "mock":
        reasons.add("mock_pipeline")
    if not snapshots or any(row.get("pipeline_mode") != "real" for row in snapshots):
        reasons.add("pipeline_mode_is_not_real")
    identities = {canonical_hash(row.get("configuration_identity", {})) for row in snapshots}
    if len(identities) != 1 or any(not row.get("configuration_identity") for row in snapshots):
        reasons.add("frozen_configuration_identity_missing_or_mixed")
    datasets = {}
    actual_checks = set()
    for result, row in zip(results, snapshots, strict=True):
        dataset = row.get("dataset_snapshot", {})
        if dataset:
            datasets[dataset["id"]] = {k: v for k, v in dataset.items() if k not in {"item_id", "metadata"}}
        if not dataset.get("content_sha256"):
            reasons.add("dataset_content_hash_missing")
        if not dataset.get("metadata", {}).get("release_manifest_sha256"):
            reasons.add("frozen_dataset_release_not_attested")
        if dataset.get("metadata", {}).get("requires_slice_review"):
            reasons.add("curriculum_scope_and_slice_review_required")
        if dataset.get("split") != evidence_scope:
            reasons.add(
                "not_a_test_split_run" if evidence_scope == "test" else "dev_purpose_on_non_dev_split"
            )
        if row.get("research_purpose", "test") != evidence_scope:
            reasons.add("calibration_or_training_run_not_test_evidence")
        if row.get("research_strict") is not True:
            reasons.add("strict_research_execution_not_attested")
        generator = row.get("generator", {})
        artifact_hash = row.get("generator_artifact", {}).get("sha256")
        server = row.get("generator_server", {})
        identity = row.get("configuration_identity", {})
        if (
            not artifact_hash
            or not identity.get("generator_model")
            or generator.get("models_reported_by_server") != [identity.get("generator_model")]
            or identity.get("generator_sha256") != artifact_hash
            or server.get("bound_to_artifact") is not True
            or server.get("sha256") != artifact_hash
        ):
            reasons.add("real_generator_artifact_not_attested")
        if generator.get("seed") != experiment.seed:
            reasons.add("generator_seed_not_attested")
        verifier = row.get("verifier", {})
        actual_checks.update(verifier.get("neural_inference_checks", []))
        retrieval = row.get("retrieval", {})
        no_retrieval_route = (
            key == "B7" and row.get("adaptive_router", {}).get("selected_route") == "no_retrieval"
        )
        if key != "B1" and not no_retrieval_route:
            if not retrieval.get("semantic_executed") or not (retrieval.get("embedding") or {}).get(
                "model_sha256"
            ):
                reasons.add("semantic_retrieval_not_attested")
            if key != "B2" and not (
                retrieval.get("rrf_executed")
                and retrieval.get("reranker_executed")
                and (retrieval.get("reranker") or {}).get("model_sha256")
            ):
                reasons.add("rrf_reranker_not_attested")
        if retrieval.get("fallbacks") or verifier.get("fallback_checks"):
            reasons.add("runtime_fallback_used")
        if family is not None:
            required = set(_required_inference(key))
            if family == "full" and (ablation is None or ablation.variant.scope_check):
                if not verifier.get("scope", {}).get("executed") or "scope_check" not in verifier.get(
                    "available_checks", []
                ):
                    reasons.add("semantic_scope_check_not_attested")
            if not required <= set(verifier.get("executed_checks", [])):
                reasons.add("actual_neural_verifier_checks_not_attested")
            ran_policy = row.get("triage_policy", {})
            ablation_row = row.get("ablation") or {}
            if ablation is not None and ablation_row.get("key") != key:
                reasons.add("ablation_configuration_not_attested")
            if ablation is not None and ablation.triage == "rules" and ran_policy.get("name") != "rule_based":
                reasons.add("ablation_triage_policy_not_attested")
            if (
                ablation is not None
                and ablation.triage == "llm"
                and (ran_policy.get("model_type") != "llm_triage" or not ran_policy.get("strict"))
            ):
                reasons.add("ablation_triage_policy_not_attested")
            # The trained policy the family inherits; a triage ablation does not run it.
            policy = ablation_row.get("inherited_triage_policy") or ran_policy
            training = policy.get("training", {})
            if (
                policy.get("model_type") != "lightgbm_multiclass"
                or not policy.get("artifact_sha256")
                or training.get("split") != "train"
                or training.get("missing_actions", ["unknown"])
                or training.get("label_method") != "counterfactual_all_repairs"
                or policy.get("cv_metrics", {}).get("n_folds") != 5
            ):
                reasons.add("trained_counterfactual_triage_not_attested")
            if not row.get("reliability_calibrator", {}).get("fit"):
                reasons.add("fitted_reliability_not_attested")
            if key == "B9" and row.get("reliability_calibrator", {}).get("variant") != "generic":
                reasons.add("separate_generic_reliability_not_attested")
            gate = row.get("gate_calibration") or {}
            uses_gate = ablation is None or ablation.variant.gate
            if uses_gate and (not gate.get("certified") or gate.get("method") != "joint_harm_crc_v1"):
                reasons.add("certified_gate_not_attested")
            group = str(dataset.get("metadata", {}).get("group_key", ""))
            fit = row.get("reliability_calibrator", {}).get("fit") or {}
            if group and (
                group in training.get("groups", [])
                or group in fit.get("groups", [])
                or group in gate.get("source_groups", [])
            ):
                reasons.add("test_source_group_leakage")
        if not result.abstained:
            if result.judge_source not in {"nli", "llm"} and result.judge_label not in {
                "normalized-exact",
                "structural-unanswerable",
            }:
                reasons.add("rule_based_judge_used")
            if result.judge_label == "nli-mapping-unadjudicated":
                reasons.add("judge_disagreement_not_adjudicated")
            if not row.get("evaluation", {}).get("faithfulness_evaluator", {}).get("independent"):
                reasons.add("independent_faithfulness_not_attested")
            faithful = row.get("evaluation", {}).get("faithfulness_evaluator", {})
            if not faithful.get("validated_against_official") or not faithful.get("validation", {}).get(
                "passed"
            ):
                reasons.add("faithfulness_fidelity_validation_missing")
        if not row.get("gpu_measurement", {}).get("available"):
            reasons.add("peak_vram_not_measured")
        if result.pipeline_run_id and result.pipeline_run.status != "succeeded":
            reasons.add("failed_pipeline_run")
    if not experiment.corpus_version_id:
        reasons.add("corpus_version_not_recorded")
    if key == "B7" and any(
        not row.get("adaptive_router", {}).get("learned")
        or not row.get("adaptive_router", {}).get("executed")
        or row.get("adaptive_router", {}).get("training", {}).get("split") != "train"
        or not row.get("adaptive_router", {}).get("artifact_sha256")
        or not row.get("adaptive_router", {}).get("question_only")
        or row.get("adaptive_router", {}).get("training", {}).get("label_method")
        != "independent_three_route_silver"
        or row.get("adaptive_router", {}).get("cv_metrics", {}).get("n_folds") != 5
        for row in snapshots
    ):
        reasons.add("trained_adaptive_router_not_attested")
    if key == "B7" and any(
        str(row.get("dataset_snapshot", {}).get("metadata", {}).get("group_key", ""))
        in row.get("adaptive_router", {}).get("training", {}).get("groups", [])
        for row in snapshots
    ):
        reasons.add("test_source_group_leakage")
    required_inference = set(_required_inference(key))
    if not required_inference <= actual_checks:
        reasons.add("actual_neural_verifier_checks_not_attested")
    if key == "B9" and any(
        row.get("triage_policy", {}).get("training", {}).get("source", {}).get("variant") != "generic"
        for row in snapshots
    ):
        reasons.add("separately_trained_generic_triage_not_attested")
    if not results:
        reasons.add("no_completed_results")
    if experiment.items_total and len(results) != experiment.items_total:
        reasons.add("incomplete_experiment")
    first = snapshots[0] if snapshots else {}
    retrieval_summary = dict(first.get("retrieval", {}))
    if isinstance(retrieval_summary.get("reranker"), dict):
        retrieval_summary["reranker_artifact"] = retrieval_summary["reranker"]
        retrieval_summary["reranker"] = retrieval_summary["reranker"].get("backend", "unknown")
    provenance = {
        "pipeline_mode": first.get("pipeline_mode", "unknown"),
        "system_key": key,
        "generator_model": ", ".join(first.get("generator", {}).get("models_reported_by_server", [])) or None,
        "seed": experiment.seed,
        "corpus_version": first.get("corpus_snapshot"),
        "datasets": list(datasets.values()),
        "configuration_identity": first.get("configuration_identity"),
        "verifier": {
            **first.get("verifier", {}),
            "actual_neural_checks": sorted(actual_checks),
            "actual_neural_checks_attested": bool(actual_checks),
        },
        "retrieval": retrieval_summary,
        "scope_check": first.get("verifier", {}).get("scope", {}),
        "triage_policy": first.get("triage_policy"),
        "gate_calibration": first.get("gate_calibration"),
        "judge_sources": sorted({source for source in judge_sources if source}),
        "assessment_basis": "persisted_per_run_execution_only",
        "n_recorded_runs": len(results),
        "evidence_scope": evidence_scope,
        "ablation": first.get("ablation"),
    }
    return Readiness(not reasons, tuple(sorted(reasons)), provenance)


def _required_inference(key: str) -> frozenset[str]:
    """The neural verifier checks a strict run of this system must execute."""
    from edutriage_core.pipeline.ablations import ablation_for

    ablation = ablation_for(key)
    if ablation is not None:
        return ablation.required_inference
    if key == "edutriage":
        return frozenset({"claim_support", "answer_support", "premise_check"})
    if key == "B9":
        return frozenset({"claim_support", "answer_support"})
    return frozenset()
