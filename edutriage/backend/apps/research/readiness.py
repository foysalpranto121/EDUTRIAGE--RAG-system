"""Assess recorded execution, never upgrade old runs using today's settings."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Readiness:
    research_ready: bool
    reasons: tuple[str, ...]
    provenance: dict

    def as_dict(self):
        return {"status": "research_ready" if self.research_ready else "development_only",
                "research_ready": self.research_ready, "reasons": list(self.reasons), **self.provenance}


def assess_experiment(experiment, *, judge_sources=()) -> Readiness:
    from .models import ItemResult
    from .protocol import canonical_hash

    results = list(ItemResult.objects.filter(experiment=experiment).select_related("pipeline_run", "dataset_item"))
    snapshots = [(result.pipeline_run.runtime_provenance or {}) if result.pipeline_run_id else {} for result in results]
    reasons = set()
    key = experiment.system_config.key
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
        if dataset.get("split") != "test":
            reasons.add("not_a_test_split_run")
        if row.get("research_purpose", "test") != "test":
            reasons.add("calibration_or_training_run_not_test_evidence")
        generator = row.get("generator", {})
        if not generator.get("models_reported_by_server") or not row.get("generator_artifact", {}).get("sha256"):
            reasons.add("real_generator_artifact_not_attested")
        if generator.get("seed") != experiment.seed:
            reasons.add("generator_seed_not_attested")
        verifier = row.get("verifier", {})
        actual_checks.update(verifier.get("neural_inference_checks", []))
        retrieval = row.get("retrieval", {})
        if key != "B1":
            if not retrieval.get("semantic_executed") or not (retrieval.get("embedding") or {}).get("model_sha256"):
                reasons.add("semantic_retrieval_not_attested")
            if key != "B2" and not (retrieval.get("rrf_executed") and retrieval.get("reranker_executed")
                    and (retrieval.get("reranker") or {}).get("model_sha256")):
                reasons.add("rrf_reranker_not_attested")
        if retrieval.get("fallbacks") or verifier.get("fallback_checks"):
            reasons.add("runtime_fallback_used")
        if key in {"edutriage", "B9"}:
            required = {"claim_support", "answer_support"}
            if key == "edutriage":
                required.add("premise_check")
                if not verifier.get("scope", {}).get("executed") or not verifier.get("available_checks", {}).get("scope_check"):
                    reasons.add("semantic_scope_check_not_attested")
            if not required <= set(verifier.get("neural_inference_checks", [])):
                reasons.add("actual_neural_verifier_checks_not_attested")
            policy = row.get("triage_policy", {})
            training = policy.get("training", {})
            if (policy.get("model_type") != "lightgbm_multiclass" or not policy.get("artifact_sha256")
                    or training.get("split") != "train" or training.get("missing_actions", ["unknown"])
                    or training.get("label_method") != "counterfactual_all_repairs"
                    or policy.get("cv_metrics", {}).get("n_folds") != 5):
                reasons.add("trained_counterfactual_triage_not_attested")
            if not row.get("reliability_calibrator", {}).get("fit"):
                reasons.add("fitted_reliability_not_attested")
            gate = row.get("gate_calibration") or {}
            if not gate.get("certified") or gate.get("method") != "joint_harm_crc_v1":
                reasons.add("certified_gate_not_attested")
            group = str(dataset.get("metadata", {}).get("group_key", ""))
            fit = row.get("reliability_calibrator", {}).get("fit") or {}
            if group and (group in training.get("groups", []) or group in fit.get("groups", []) or group in gate.get("source_groups", [])):
                reasons.add("test_source_group_leakage")
        if not result.abstained:
            if result.judge_source not in {"nli", "llm"} and result.judge_label != "normalized-exact":
                reasons.add("rule_based_judge_used")
            if not row.get("evaluation", {}).get("faithfulness_evaluator", {}).get("independent"):
                reasons.add("independent_faithfulness_not_attested")
        if not row.get("gpu_measurement", {}).get("available"):
            reasons.add("peak_vram_not_measured")
        if result.pipeline_run_id and result.pipeline_run.status != "succeeded":
            reasons.add("failed_pipeline_run")
    if not experiment.corpus_version_id:
        reasons.add("corpus_version_not_recorded")
    if key == "B7":
        reasons.add("adaptive_rag_router_is_heuristic_not_trained")
    if not results:
        reasons.add("no_completed_results")
    if experiment.items_total and len(results) != experiment.items_total:
        reasons.add("incomplete_experiment")
    first = snapshots[0] if snapshots else {}
    provenance = {"pipeline_mode": first.get("pipeline_mode", "unknown"), "system_key": key,
        "generator_model": first.get("generator", {}).get("models_reported_by_server"),
        "seed": experiment.seed, "corpus_version": first.get("configuration_identity", {}).get("corpus_version_id"),
        "datasets": list(datasets.values()), "configuration_identity": first.get("configuration_identity"),
        "verifier": {**first.get("verifier", {}), "actual_neural_checks": sorted(actual_checks),
            "actual_neural_checks_attested": bool(actual_checks)},
        "retrieval": first.get("retrieval", {}), "scope_check": first.get("verifier", {}).get("scope", {}),
        "triage_policy": first.get("triage_policy"), "gate_calibration": first.get("gate_calibration"),
        "judge_sources": sorted({source for source in judge_sources if source}),
        "assessment_basis": "persisted_per_run_execution_only", "n_recorded_runs": len(results)}
    return Readiness(not reasons, tuple(sorted(reasons)), provenance)
