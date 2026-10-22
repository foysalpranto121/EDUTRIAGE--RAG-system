import {
  Ban,
  BookMarked,
  CheckCircle2,
  CircleDashed,
  Lightbulb,
  Loader2,
  UserRoundCheck,
  XCircle,
} from "lucide-react";
import type {
  ActionName,
  ExperimentStatus,
  FailureType,
  Outcome,
  RunStatus,
  Slice,
  Stage,
  SystemKind,
  TextbookStatus,
} from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Tooltip } from "@/components/ui/menu";

export const OUTCOME_META: Record<Outcome, { label: string; short: string; tone: "green" | "blue" | "amber"; icon: typeof CheckCircle2; color: string }> = {
  answered: { label: "Checked against your textbook", short: "Answered", tone: "green", icon: CheckCircle2, color: "var(--chart-3)" },
  premise_corrected: { label: "Misconception corrected", short: "Misconception corrected", tone: "blue", icon: Lightbulb, color: "var(--chart-1)" },
  deferred: { label: "Not in your textbook", short: "Deferred", tone: "amber", icon: UserRoundCheck, color: "var(--chart-4)" },
};

export function OutcomeBadge({ outcome, long, size = "sm" }: { outcome: Outcome; long?: boolean; size?: "sm" | "md" }) {
  const m = OUTCOME_META[outcome];
  return (
    <Badge tone={m.tone} size={size}>
      <m.icon />
      {long ? m.label : m.short}
    </Badge>
  );
}

export function RunStatusBadge({ status }: { status: RunStatus }) {
  switch (status) {
    case "queued":
      return <Badge tone="gray" dot>Queued</Badge>;
    case "running":
      return (
        <Badge tone="blue">
          <Loader2 className="animate-spin" />
          Running
        </Badge>
      );
    case "succeeded":
      return <Badge tone="green" dot>Completed</Badge>;
    case "failed":
      return (
        <Badge tone="red">
          <XCircle />
          Failed
        </Badge>
      );
    case "cancelled":
      return (
        <Badge tone="gray">
          <Ban />
          Cancelled
        </Badge>
      );
  }
}

export function ExperimentStatusBadge({ status }: { status: ExperimentStatus }) {
  const map: Record<ExperimentStatus, { tone: "gray" | "blue" | "green" | "red" | "amber"; label: string; pulse?: boolean }> = {
    draft: { tone: "gray", label: "Draft" },
    queued: { tone: "gray", label: "Queued" },
    running: { tone: "blue", label: "Running", pulse: true },
    awaiting_evaluation: { tone: "blue", label: "Awaiting evaluation" },
    succeeded: { tone: "green", label: "Completed" },
    failed: { tone: "red", label: "Failed" },
    cancelled: { tone: "amber", label: "Cancelled" },
  };
  const m = map[status];
  return (
    <Badge tone={m.tone} dot pulse={m.pulse}>
      {m.label}
    </Badge>
  );
}

export function TextbookStatusBadge({ status }: { status: TextbookStatus }) {
  if (status === "ready") return <Badge tone="green" dot>Ready</Badge>;
  if (status === "processing")
    return (
      <Badge tone="blue">
        <Loader2 className="animate-spin" />
        Processing
      </Badge>
    );
  if (status === "failed") return <Badge tone="red" dot>Failed</Badge>;
  return (
    <Badge tone="gray">
      <CircleDashed />
      Uploaded
    </Badge>
  );
}

export function SystemKindBadge({ kind }: { kind: SystemKind }) {
  const map = {
    ours: { tone: "purple" as const, label: "Ours" },
    baseline: { tone: "gray" as const, label: "Baseline" },
    ablation: { tone: "amber" as const, label: "Ablation" },
    mock: { tone: "blue" as const, label: "Mock" },
  }[kind];
  return <Badge tone={map.tone}>{map.label}</Badge>;
}

export const SLICE_META: Record<Slice, { label: string; description: string }> = {
  S1: { label: "Answerable", description: "Direct questions answerable from the textbook" },
  S2: { label: "Compositional", description: "Needs a book fact plus a second fact" },
  S3: { label: "False premise", description: "Question built on a misconception" },
  S4: { label: "Out-of-syllabus", description: "Topic is not in the corpus" },
  S5: { label: "Local curriculum", description: "Contamination-free team-written questions" },
};

export function SliceBadge({ slice, withLabel }: { slice: Slice; withLabel?: boolean }) {
  return (
    <Tooltip content={`${SLICE_META[slice].label}: ${SLICE_META[slice].description}`}>
      <span className="inline-flex h-5 cursor-default items-center gap-1 rounded border border-border bg-surface px-1.5 font-mono text-[11px] font-medium text-muted-foreground">
        {slice}
        {withLabel && <span className="font-sans">{SLICE_META[slice].label}</span>}
      </span>
    </Tooltip>
  );
}

export const STAGE_LABEL: Record<Stage, string> = {
  retrieve: "Retrieve",
  premise_check: "Premise check",
  draft: "Draft",
  verify: "Verify",
  triage: "Triage",
  action: "Action",
  gate: "Release gate",
  output: "Output",
};

export const ACTION_LABEL: Record<ActionName, string> = {
  re_retrieve: "Re-retrieve",
  reground: "Reground",
  decompose: "Decompose",
  repair_claims: "Repair claims",
  correct_premise: "Correct premise",
  rescope: "Rescope",
  defer: "Defer",
};

export const FAILURE_LABEL: Record<FailureType, string> = {
  retrieval_miss: "Retrieval miss",
  grounding_failure: "Grounding failure",
  compositional_gap: "Compositional gap",
  partial_hallucination: "Partial hallucination",
  false_premise: "False premise",
  scope_drift: "Scope drift",
  out_of_syllabus: "Out-of-syllabus",
};

export function SourceBadge({ source }: { source: string }) {
  return (
    <Badge tone="outline">
      <BookMarked />
      {source}
    </Badge>
  );
}
