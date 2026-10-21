import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import type { MetricName, MetricValue } from "@/api/types";
import { cn, formatMs, formatPercent } from "@/lib/utils";

export interface MetricDef {
  key: MetricName;
  label: string;
  hint: string;
  format: (v: number) => string;
  lowerIsBetter?: boolean;
}

const pct = (v: number) => formatPercent(v, 1);

export const METRIC_DEFS: MetricDef[] = [
  { key: "accuracy", label: "Accuracy", hint: "Correct responses across all slices", format: pct },
  { key: "selective_accuracy", label: "Selective accuracy", hint: "Correctness among released, scored answers", format: pct },
  { key: "harmful_rate", label: "Harmful-response rate", hint: "Wrong answer, accepted false premise, or unflagged out-of-syllabus answer", format: pct, lowerIsBetter: true },
  { key: "coverage", label: "Coverage", hint: "Answerable questions that received an answer", format: pct },
  { key: "aurc", label: "AURC", hint: "Area under the risk–coverage curve", format: (v) => v.toFixed(3), lowerIsBetter: true },
  { key: "premise_detection", label: "Premise detection", hint: "False-premise questions (S3) whose premise was corrected", format: pct },
  { key: "abstention_recall", label: "Abstention recall", hint: "Out-of-syllabus questions (S4) that were deferred", format: pct },
  { key: "mean_latency_ms", label: "Mean latency", hint: "Per question on the RTX 3050 Ti", format: (v) => formatMs(v), lowerIsBetter: true },
  { key: "p95_latency_ms", label: "p95 latency", hint: "95th-percentile end-to-end latency", format: (v) => formatMs(v), lowerIsBetter: true },
  { key: "mean_llm_calls", label: "LLM calls / question", hint: "Mean number of generator calls", format: (v) => v.toFixed(2), lowerIsBetter: true },
];

export const EXTRA_METRICS: MetricDef[] = [
  { key: "premise_precision", label: "Premise precision", hint: "Premise detections that were genuine false premises", format: pct },
  { key: "premise_recall", label: "Premise recall", hint: "False premises that were detected", format: pct },
  { key: "over_abstention", label: "Over-abstention", hint: "Answerable questions that were deferred", format: pct, lowerIsBetter: true },
  { key: "osr", label: "Out-of-scope term ratio", hint: "Answer terms outside the learner's curriculum", format: (v) => v.toFixed(3), lowerIsBetter: true },
];

export function MetricCard({
  def,
  value,
  reference,
  partial,
}: {
  def: MetricDef;
  value: MetricValue | undefined;
  reference?: MetricValue;
  partial?: boolean;
}) {
  const v = value?.value;
  const valid = v != null && !Number.isNaN(v);
  const referenceValue = reference?.value;
  const delta = valid && referenceValue != null && !Number.isNaN(referenceValue) ? v - referenceValue : null;
  const better = delta == null ? null : def.lowerIsBetter ? delta < 0 : delta > 0;
  return (
    <div className="rounded-lg border border-border bg-background p-4 shadow-sm" title={def.hint}>
      <p className="truncate text-[13px] text-muted-foreground">{def.label}</p>
      <div className="mt-2 flex items-baseline gap-2">
        <p className="tabular text-[22px] font-semibold tracking-tight">{valid ? def.format(v) : "—"}</p>
        {delta != null && Math.abs(delta) > 1e-9 && (
          <span className={cn("inline-flex items-center text-xs font-medium", better ? "text-green" : "text-red")}>
            {delta > 0 ? <ArrowUpRight className="size-3.5" /> : <ArrowDownRight className="size-3.5" />}
            {def.key === "mean_latency_ms" ? formatMs(Math.abs(delta)) : def.format(Math.abs(delta))}
          </span>
        )}
      </div>
      <p className="tabular mt-1 truncate text-xs text-faint">
        {valid && value?.ci_low != null && value.ci_high != null
          ? `95% CI ${def.format(value.ci_low)} – ${def.format(value.ci_high)}`
          : valid
            ? partial
              ? "Partial (run in progress)"
              : def.hint
            : "Not applicable to these slices"}
      </p>
    </div>
  );
}
