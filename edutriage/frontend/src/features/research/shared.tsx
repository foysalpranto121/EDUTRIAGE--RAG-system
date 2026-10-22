import { BadgeCheck, FlaskRound, ShieldAlert } from "lucide-react";
import type { Metrics } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Callout } from "@/components/ui/misc";
import { isMockMode } from "@/lib/utils";

/** Shown wherever synthetic metrics could be mistaken for real results. */
export function MockMetricsNotice({ className }: { className?: string }) {
  if (!isMockMode) return null;
  return (
    <Callout tone="amber" icon={FlaskRound} className={className} title="Synthetic sample data">
      These numbers come from the in-browser mock API so the UI can be built before the backend exists. They are not
      experimental results. Don't use them in the paper.
    </Callout>
  );
}

type EvidenceReadiness = {
  researchReady: boolean;
  status: "research_ready" | "development_only" | "unknown";
  reasons: string[];
  /** "dev" for the ablation study on the development split; never test evidence. */
  scope: "test" | "dev";
};

const REASON_LABELS: Record<string, string> = {
  pipeline_mode_is_not_real: "the real pipeline was not enabled",
  mock_pipeline: "the scripted mock pipeline was used",
  real_generator_model_not_recorded: "a real generator model was not recorded",
  neural_verifier_not_configured: "a neural verifier was not configured",
  neural_verifier_weights_not_available: "neural verifier weights were unavailable",
  actual_neural_verifier_checks_not_attested: "the actual neural verifier checks were not attested",
  semantic_retrieval_not_attested: "semantic retrieval execution was not recorded",
  rrf_reranker_not_attested: "RRF and cross-encoder execution were not recorded",
  semantic_scope_check_not_attested: "semantic scope-check execution was not recorded",
  frozen_dataset_release_not_attested: "the dataset is not tied to a frozen release",
  frozen_configuration_identity_missing_or_mixed: "the frozen model/corpus configuration is missing or mixed",
  trained_counterfactual_triage_not_attested: "the trained counterfactual triage policy was not attested",
  fitted_reliability_not_attested: "the fitted reliability calibrator was not recorded",
  certified_gate_not_attested: "a certified conformal gate was not recorded",
  independent_faithfulness_not_attested: "independent faithfulness evaluation was not recorded",
  peak_vram_not_measured: "peak device VRAM was not measured",
  runtime_fallback_used: "a required component used a fallback",
  test_source_group_leakage: "a test source group overlaps training or calibration",
  semantic_retrieval_not_implemented: "semantic embedding retrieval is not implemented",
  rrf_reranker_not_implemented: "RRF fusion and cross-encoder reranking are not implemented",
  semantic_scope_check_not_implemented: "semantic curriculum-scope checking is not implemented",
  trained_triage_policy_not_registered: "no trained triage policy was registered",
  triage_policy_training_split_not_recorded: "the triage policy is not tied to a training split",
  triage_policy_file_not_available: "the trained triage-policy file was unavailable",
  active_gate_calibration_missing: "there was no active gate calibration",
  gate_calibration_not_from_calibration_split: "the gate was not calibrated on the calibration split",
  corpus_version_not_recorded: "the corpus version was not recorded",
  no_datasets_attached: "no dataset was attached",
  no_test_split_in_experiment: "the experiment did not include a test split",
  dataset_content_hash_missing: "an attached dataset has no immutable content hash",
  judge_source_not_recorded: "the evaluation judge was not recorded",
  rule_based_judge_used: "a rule-based judge was used",
  in_browser_mock_api: "the in-browser mock API generated the data",
  synthetic_metrics: "the metric values are synthetic",
  provenance_not_recorded: "this run predates provenance tracking",
  dev_purpose_on_non_dev_split: "an ablation (dev) run used items outside the dev split",
  ablation_configuration_not_attested: "the ablation configuration was not recorded",
  ablation_triage_policy_not_attested: "the ablation did not run the triage policy it replaces the learned one with",
  mixed_test_and_dev_evidence: "test and dev (ablation) evidence were mixed",
};

/**
 * Treat missing metadata conservatively: older snapshots remain useful for
 * debugging, but cannot be silently upgraded to paper evidence.
 */
export function evidenceReadiness(metrics: Metrics | null | undefined): EvidenceReadiness {
  const provenance = metrics?.provenance;
  if (!provenance) {
    return {
      researchReady: false,
      status: "unknown",
      reasons: ["provenance_not_recorded"],
      scope: "test",
    };
  }
  return {
    researchReady: provenance.research_ready,
    status: provenance.status,
    reasons: provenance.reasons,
    scope: provenance.evidence_scope === "dev" ? "dev" : "test",
  };
}

function reasonLabel(reason: string) {
  return REASON_LABELS[reason] ?? reason.replaceAll("_", " ");
}

export function EvidenceReadinessBadge({ metrics }: { metrics: Metrics | null | undefined }) {
  const readiness = evidenceReadiness(metrics);
  if (readiness.researchReady && readiness.scope === "dev") {
    return (
      <Badge tone="blue" title="Passed the checks on the development split: ablation evidence, not a test result.">
        Ablation ready (dev)
      </Badge>
    );
  }
  if (readiness.researchReady) {
    return <Badge tone="green" title="The recorded configuration passed the research-readiness checks.">Research ready</Badge>;
  }
  if (readiness.status === "unknown") {
    return <Badge tone="amber" title="No provenance was recorded for this metric snapshot.">Unverified evidence</Badge>;
  }
  return <Badge tone="amber" title={readiness.reasons.map(reasonLabel).join("; ")}>Development only</Badge>;
}

/** A visible, human-readable guardrail beside real backend metrics. */
export function ResearchReadinessNotice({ metrics, className }: { metrics: Metrics | null | undefined; className?: string }) {
  const readiness = evidenceReadiness(metrics);
  if (readiness.researchReady && readiness.scope === "dev") {
    return (
      <Callout tone="blue" icon={BadgeCheck} className={className} title="Ablation evidence (dev split)">
        This run passed the recorded runtime checks on the development split. Report it in the ablation table only,
        never as a test result. Keep its provenance with any reported number.
      </Callout>
    );
  }
  if (readiness.researchReady) {
    return (
      <Callout tone="green" icon={BadgeCheck} className={className} title="Research-ready evidence">
        This snapshot passed the recorded runtime checks. Human evaluation, baseline fidelity and statistical
        reporting still need verification before publication. Keep its provenance with any reported result.
      </Callout>
    );
  }
  const reasonText = readiness.reasons.map(reasonLabel);
  return (
    <Callout
      tone="amber"
      icon={ShieldAlert}
      className={className}
      title={readiness.status === "unknown" ? "Evidence readiness is unknown" : "Development-only evidence"}
    >
      Do not use these metrics in the paper. {reasonText.join("; ")}.
    </Callout>
  );
}

export const GENERATORS = [
  { value: "qwen2.5-3b-instruct-q4_k_m", label: "Qwen2.5-3B-Instruct · Q4_K_M", description: "Primary generator · ~2.0 GB VRAM" },
  { value: "llama-3.2-3b-instruct-q4_k_m", label: "Llama-3.2-3B-Instruct · Q4_K_M", description: "Second family · ~2.0 GB VRAM" },
  { value: "qwen2.5-1.5b-instruct-q4_k_m", label: "Qwen2.5-1.5B-Instruct · Q4_K_M", description: "Scale study · ~1.0 GB VRAM" },
  { value: "qwen3-4b-instruct-q4_k_m", label: "Qwen3-4B-Instruct · Q4_K_M", description: "Scale study · ~3.3 GB VRAM, verifier on CPU" },
];
