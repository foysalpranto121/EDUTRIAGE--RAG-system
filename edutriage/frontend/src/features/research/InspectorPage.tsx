import * as React from "react";
import { useParams } from "react-router";
import { toast } from "sonner";
import { Copy, Cpu, Hash, Layers, Timer, Workflow, Zap } from "lucide-react";
import { errorMessage } from "@/api/client";
import { useRun, useTrace } from "@/api/queries";
import type { Stage, TraceStep } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { AnswerCard } from "@/components/domain/answer-card";
import { RunStatusBadge, STAGE_LABEL } from "@/components/domain/status";
import { StepDetail, TraceTimeline } from "@/components/domain/trace";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Callout, EmptyState, PageHeader, Skeleton, Stat } from "@/components/ui/misc";
import { Tooltip } from "@/components/ui/menu";
import { formatMs, formatNumber, shortId } from "@/lib/utils";

const STAGE_COLORS: Record<Stage, string> = {
  retrieve: "var(--chart-6)",
  premise_check: "var(--chart-2)",
  draft: "var(--chart-1)",
  verify: "var(--chart-3)",
  triage: "var(--chart-5)",
  action: "var(--chart-4)",
  gate: "var(--chart-3)",
  output: "var(--chart-6)",
};

function pickDefault(steps: TraceStep[]) {
  const triageAction = steps.find((s) => s.decision?.kind === "triage" && s.decision.chosen !== "accept");
  const gate = steps.find((s) => s.stage === "gate");
  return (triageAction ?? gate ?? steps[steps.length - 1])?.order ?? null;
}

function LatencyBar({ stages }: { stages: Partial<Record<Stage, number>> }) {
  const entries = (Object.entries(stages) as [Stage, number][]).filter(([, v]) => v > 0);
  const total = entries.reduce((a, [, v]) => a + v, 0);
  if (!total) return null;
  return (
    <div className="grid gap-2">
      <div className="flex h-2.5 overflow-hidden rounded-full bg-subtle">
        {entries.map(([k, v]) => (
          <Tooltip key={k} content={`${STAGE_LABEL[k]} · ${formatMs(v)}`}>
            <span className="h-full border-r border-background last:border-0" style={{ width: `${(v / total) * 100}%`, background: STAGE_COLORS[k] }} />
          </Tooltip>
        ))}
      </div>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {entries.map(([k, v]) => (
          <li key={k} className="flex items-center gap-1.5">
            <span className="size-2 rounded-sm" style={{ background: STAGE_COLORS[k] }} />
            {STAGE_LABEL[k]} <span className="tabular font-mono text-faint">{formatMs(v)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function InspectorPage() {
  const { runId = "" } = useParams();
  const { data: run, isLoading, isError, error } = useRun(runId);
  const live = run?.status === "running" || run?.status === "queued";
  const { data: trace } = useTrace(runId, !!live);
  const steps = trace?.steps ?? [];
  const [selected, setSelected] = React.useState<number | null>(null);
  usePageMeta([{ label: "Inspector" }, { label: run ? `Run ${shortId(run.id)}` : "Run" }]);

  React.useEffect(() => {
    if (selected == null && steps.length && !live) setSelected(pickDefault(steps));
  }, [steps, selected, live]);

  if (isLoading) {
    return (
      <PageContainer wide>
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="mt-6 h-96 w-full" />
      </PageContainer>
    );
  }
  if (isError || !run) {
    return (
      <PageContainer>
        <Callout tone="red" title="Couldn't load this run">
          {errorMessage(error)}
        </Callout>
      </PageContainer>
    );
  }

  const step = steps.find((s) => s.order === selected) ?? null;
  const rounds = Math.max(0, ...steps.map((s) => s.round));

  return (
    <PageContainer wide>
      <PageHeader
        eyebrow={
          <div className="flex flex-wrap items-center gap-2">
            <RunStatusBadge status={run.status} />
            <Badge tone={run.system_key === "edutriage" ? "purple" : "gray"}>{run.system_name}</Badge>
            <Tooltip content="Copy run ID">
              <button
                type="button"
                onClick={() => navigator.clipboard.writeText(run.id).then(() => toast.success("Run ID copied"), () => toast.error("Copy failed"))}
                className="inline-flex items-center gap-1 rounded px-1 font-mono text-xs text-muted-foreground hover:bg-hover hover:text-foreground"
              >
                <Hash className="size-3" />
                {shortId(run.id)}
                <Copy className="size-3" />
              </button>
            </Tooltip>
          </div>
        }
        title={run.question_text}
        description={`${run.model_name} · ${run.corpus_version}`}
      />

      <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Latency" value={formatMs(run.elapsed_ms)} icon={Timer} />
        <Stat label="LLM calls" value={run.cost?.llm_calls ?? "—"} icon={Zap} />
        <Stat label="Tokens in / out" value={run.cost ? `${formatNumber(run.cost.tokens_in)} / ${formatNumber(run.cost.tokens_out)}` : "—"} icon={Workflow} />
        <Stat label="Peak VRAM" value={run.cost ? `${formatNumber(run.cost.peak_vram_mb)} MB` : "—"} hint="of 4,096 MB" icon={Cpu} />
        <Stat label="Repair rounds" value={rounds} hint="Budget B = 2" icon={Layers} />
      </div>

      {run.cost && Object.keys(run.cost.stage_latency_ms).length > 0 && (
        <div className="mt-4 rounded-lg border border-border bg-background p-4 shadow-sm">
          <p className="mb-3 text-xs font-medium text-muted-foreground">Where the time went</p>
          <LatencyBar stages={run.cost.stage_latency_ms} />
        </div>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,420px)_1fr]">
        <Card className="self-start">
          <CardHeader>
            <CardTitle>Trace</CardTitle>
          </CardHeader>
          <CardContent className="pt-3">
            {steps.length === 0 && !live ? (
              <EmptyState title="No steps recorded" />
            ) : (
              <TraceTimeline
                steps={steps}
                selected={selected}
                onSelect={setSelected}
                liveStage={live ? (run.status === "queued" ? "queue (waiting for GPU)" : run.current_stage ? STAGE_LABEL[run.current_stage].toLowerCase() : null) : null}
              />
            )}
          </CardContent>
        </Card>
        <div className="grid content-start gap-6">
          <Card className="lg:sticky lg:top-20">
            <CardContent>
              {step ? <StepDetail step={step} /> : <p className="text-[13px] text-muted-foreground">Select a step to see its signals and decisions.</p>}
            </CardContent>
          </Card>
          {!live && (
            <div className="grid gap-2">
              <p className="text-xs font-medium text-muted-foreground">Final response</p>
              <AnswerCard run={run} feedback={false} />
            </div>
          )}
          {live && (
            <Button variant="secondary" className="w-fit" disabled>
              Waiting for the run to finish…
            </Button>
          )}
        </div>
      </div>
    </PageContainer>
  );
}
