import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Metrics } from "@/api/types";
import { EvidenceReadinessBadge, ResearchReadinessNotice, evidenceReadiness } from "./shared";

const metrics: Metrics = {
  accuracy: { value: 0.7 },
  harmful_rate: { value: 0.1 },
  coverage: { value: 0.8 },
  aurc: { value: 0.2 },
  premise_detection: { value: 0.6 },
  abstention_recall: { value: 0.75 },
  over_abstention: { value: 0.05 },
  osr: { value: 0.02 },
  mean_latency_ms: { value: 9000 },
  mean_llm_calls: { value: 2 },
};

describe("experiment evidence readiness", () => {
  it("treats a snapshot without provenance as unverified", () => {
    expect(evidenceReadiness(metrics)).toEqual({
      researchReady: false,
      status: "unknown",
      reasons: ["provenance_not_recorded"],
      scope: "test",
    });
  });

  it("explains why development-only metrics cannot be reported", () => {
    render(
      <ResearchReadinessNotice
        metrics={{
          ...metrics,
          provenance: {
            status: "development_only",
            research_ready: false,
            reasons: ["mock_pipeline", "rule_based_judge_used"],
          },
        }}
      />,
    );

    expect(screen.getByText("Development-only evidence")).toBeInTheDocument();
    expect(screen.getByText(/Do not use these metrics in the paper/)).toBeInTheDocument();
    expect(screen.getByText(/scripted mock pipeline/)).toBeInTheDocument();
    expect(screen.getByText(/rule-based judge/)).toBeInTheDocument();
  });
});

describe("ablation (dev) evidence", () => {
  it("is never presented as a test result", () => {
    const metrics = {
      provenance: { status: "research_ready", research_ready: true, reasons: [], evidence_scope: "dev" },
    } as unknown as Metrics;
    expect(evidenceReadiness(metrics).scope).toBe("dev");
    render(<EvidenceReadinessBadge metrics={metrics} />);
    expect(screen.getByText("Ablation ready (dev)")).toBeInTheDocument();
    expect(screen.queryByText("Research ready")).not.toBeInTheDocument();
  });
});
