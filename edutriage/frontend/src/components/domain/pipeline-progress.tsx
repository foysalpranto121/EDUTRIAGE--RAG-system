import * as React from "react";
import { Check, Clock, Loader2, X } from "lucide-react";
import { useTrace } from "@/api/queries";
import type { ActionName, PipelineRun, Stage, TraceStep } from "@/api/types";
import { Button } from "@/components/ui/button";
import { cn, formatMs } from "@/lib/utils";

const DONE_LABEL: Record<Stage, string> = {
  retrieve: "Searched your textbook",
  premise_check: "Checked the question for misconceptions",
  draft: "Wrote a draft answer",
  verify: "Checked each sentence against your textbook",
  triage: "Decided what to fix",
  action: "Fixed a problem",
  gate: "Final reliability check",
  output: "Done",
};

const CURRENT_LABEL: Record<Stage, string> = {
  retrieve: "Searching your textbook",
  premise_check: "Checking the question",
  draft: "Writing an answer",
  verify: "Checking the answer",
  triage: "Deciding what to fix",
  action: "Fixing a problem",
  gate: "Final check",
  output: "Finishing",
};

const ACTION_DONE: Record<ActionName, string> = {
  re_retrieve: "Searched the textbook again",
  reground: "Rewrote the answer from the evidence",
  decompose: "Split the question into parts",
  repair_claims: "Removed details the textbook doesn't support",
  correct_premise: "Corrected a misconception in the question",
  rescope: "Rewrote the answer at your level",
  defer: "Prepared a note for your teacher",
};

const ACTION_CURRENT: Record<ActionName, string> = {
  re_retrieve: "Searching the textbook again",
  reground: "Rewriting from the evidence",
  decompose: "Splitting the question into parts",
  repair_claims: "Removing unsupported details",
  correct_premise: "Correcting a misconception",
  rescope: "Rewriting at your level",
  defer: "Preparing a note for your teacher",
};

function label(step: { stage: Stage; action: ActionName | null }, done: boolean) {
  if (step.stage === "action" && step.action) return done ? ACTION_DONE[step.action] : ACTION_CURRENT[step.action];
  return done ? DONE_LABEL[step.stage] : CURRENT_LABEL[step.stage];
}

function useElapsed(startIso: string | null, running: boolean, base: number) {
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(t);
  }, [running]);
  if (!startIso || !running) return base;
  return Math.max(base, now - new Date(startIso).getTime());
}

export function PipelineProgress({
  run,
  onCancel,
  cancelling,
  className,
}: {
  run: PipelineRun;
  onCancel?: () => void;
  cancelling?: boolean;
  className?: string;
}) {
  const running = run.status === "running";
  const { data } = useTrace(run.id, running);
  const elapsed = useElapsed(run.started_at, running, run.elapsed_ms);
  const steps = (data?.steps ?? []).filter((s: TraceStep) => s.stage !== "triage" && s.stage !== "output");

  return (
    <div
      className={cn("overflow-hidden rounded-lg border border-border bg-background shadow-sm", className)}
      aria-live="polite"
      aria-busy={run.status === "queued" || running}
    >
      <div className="flex items-center gap-3 border-b border-border bg-surface px-4 py-3">
        {run.status === "queued" ? (
          <Clock className="size-4 text-muted-foreground" />
        ) : (
          <Loader2 className="size-4 animate-spin text-blue" />
        )}
        <p className="flex-1 text-[13px] font-medium">
          {run.status === "queued"
            ? run.queue_position
              ? `Waiting for ${run.queue_position} question${run.queue_position > 1 ? "s" : ""} ahead of yours`
              : "Starting…"
            : run.current_stage
              ? `${label({ stage: run.current_stage, action: run.current_action }, false)}…`
              : "Working…"}
        </p>
        <span className="tabular font-mono text-xs text-muted-foreground">{formatMs(elapsed)}</span>
        {onCancel && (
          <Button variant="ghost" size="xs" onClick={onCancel} loading={cancelling} aria-label="Cancel question">
            <X />
            Cancel
          </Button>
        )}
      </div>
      <ol className="grid gap-0.5 px-4 py-3">
        {steps.map((s) => (
          <li key={s.order} className="flex animate-fade-in items-center gap-2.5 py-1 text-[13px] text-muted-foreground">
            <span className="flex size-4 items-center justify-center rounded-full bg-green-bg text-green">
              <Check className="size-3" strokeWidth={3} />
            </span>
            <span className="flex-1">{label(s, true)}</span>
            <span className="tabular font-mono text-[11px] text-faint">{formatMs(s.duration_ms)}</span>
          </li>
        ))}
        {running && run.current_stage && run.current_stage !== "triage" && run.current_stage !== "output" && (
          <li className="flex items-center gap-2.5 py-1 text-[13px] font-medium text-foreground">
            <span className="flex size-4 items-center justify-center">
              <span className="size-2 animate-pulse-dot rounded-full bg-blue" />
            </span>
            {label({ stage: run.current_stage, action: run.current_action }, false)}
          </li>
        )}
        {run.status === "queued" && (
          <li className="py-1 text-[13px] text-muted-foreground">
            The tutor answers one question at a time on this computer's GPU.
          </li>
        )}
      </ol>
    </div>
  );
}
