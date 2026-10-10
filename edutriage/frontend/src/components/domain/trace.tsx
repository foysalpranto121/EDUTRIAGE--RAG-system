import {
  CheckCheck,
  Gauge,
  GitBranch,
  PenLine,
  Search,
  Send,
  ShieldQuestion,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import type { GateDecision, Stage, TraceStep, TriageDecision } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { CodeBlock } from "@/components/ui/misc";
import { cn, formatMs } from "@/lib/utils";
import { ACTION_LABEL, FAILURE_LABEL, STAGE_LABEL } from "./status";

const STAGE_ICON: Record<Stage, LucideIcon> = {
  retrieve: Search,
  premise_check: ShieldQuestion,
  draft: PenLine,
  verify: CheckCheck,
  triage: GitBranch,
  action: Wrench,
  gate: Gauge,
  output: Send,
};

const STAGE_TONE: Partial<Record<Stage, string>> = {
  premise_check: "text-purple bg-purple-bg border-purple-border",
  triage: "text-blue bg-blue-bg border-blue-border",
  action: "text-amber bg-amber-bg border-amber-border",
  gate: "text-green bg-green-bg border-green-border",
};

export function stepTitle(s: Pick<TraceStep, "stage" | "action">) {
  return s.stage === "action" && s.action ? ACTION_LABEL[s.action] : STAGE_LABEL[s.stage];
}

export function TraceTimeline({
  steps,
  selected,
  onSelect,
  liveStage,
}: {
  steps: TraceStep[];
  selected: number | null;
  onSelect: (order: number) => void;
  liveStage?: string | null;
}) {
  return (
    <ol className="relative grid gap-1" aria-label="Pipeline steps">
      {steps.map((s, i) => {
        const Icon = STAGE_ICON[s.stage];
        const active = selected === s.order;
        return (
          <li key={s.order} className="relative">
            {i < steps.length - 1 && <span className="absolute left-[19px] top-9 h-[calc(100%-20px)] w-px bg-border" aria-hidden />}
            <button
              type="button"
              onClick={() => onSelect(s.order)}
              aria-current={active ? "step" : undefined}
              className={cn(
                "flex w-full items-start gap-3 rounded-lg border px-2 py-2 text-left transition-colors",
                active ? "border-border-strong bg-surface shadow-sm" : "border-transparent hover:bg-hover",
              )}
            >
              <span
                className={cn(
                  "relative z-10 flex size-[22px] shrink-0 translate-x-[6px] items-center justify-center rounded-md border bg-background text-muted-foreground",
                  STAGE_TONE[s.stage],
                )}
              >
                <Icon className="size-3" />
              </span>
              <span className="ml-1.5 min-w-0 flex-1">
                <span className="flex items-center gap-2">
                  <span className="text-[13px] font-medium">{stepTitle(s)}</span>
                  {s.round > 0 && (
                    <Badge tone="outline" className="h-4 px-1.5 text-[10px]">
                      round {s.round}
                    </Badge>
                  )}
                  <span className="tabular ml-auto font-mono text-[11px] text-faint">{formatMs(s.duration_ms)}</span>
                </span>
                <span className="mt-0.5 block text-xs leading-relaxed text-muted-foreground">{s.summary}</span>
              </span>
            </button>
          </li>
        );
      })}
      {liveStage && (
        <li className="flex items-center gap-3 px-2 py-2 text-[13px] text-muted-foreground">
          <span className="ml-[6px] flex size-[22px] items-center justify-center">
            <span className="size-2 animate-pulse-dot rounded-full bg-blue" />
          </span>
          <span className="ml-1.5">Running {liveStage}…</span>
        </li>
      )}
    </ol>
  );
}

function SignalRow({ name, value }: { name: string; value: number | string | boolean }) {
  const isUnit = typeof value === "number" && value >= 0 && value <= 1 && !Number.isInteger(value);
  return (
    <tr className="border-b border-border last:border-0">
      <td className="py-2 pr-4 font-mono text-xs text-muted-foreground">{name}</td>
      <td className="py-2 text-right">
        <span className="inline-flex items-center gap-2">
          {isUnit && (
            <span className="hidden h-1 w-16 overflow-hidden rounded-full bg-subtle sm:inline-block">
              <span className="block h-full rounded-full bg-foreground/70" style={{ width: `${(value as number) * 100}%` }} />
            </span>
          )}
          <span className="tabular font-mono text-xs font-medium">{String(value)}</span>
        </span>
      </td>
    </tr>
  );
}

function TriageView({ d }: { d: TriageDecision }) {
  const entries = Object.entries(d.probabilities).sort((a, b) => b[1] - a[1]);
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <span className="text-muted-foreground">Decision</span>
        <Badge tone={d.chosen === "accept" ? "green" : "amber"} size="md">
          {d.chosen === "accept" ? "Accept" : ACTION_LABEL[d.chosen]}
        </Badge>
        {d.failure_type && (
          <>
            <span className="text-muted-foreground">because of</span>
            <Badge tone="gray" size="md">
              {FAILURE_LABEL[d.failure_type]}
            </Badge>
          </>
        )}
      </div>
      <div className="grid gap-1.5">
        {entries.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[120px_1fr_44px] items-center gap-3 text-xs">
            <span className={cn("truncate font-mono", k === d.chosen ? "font-semibold text-foreground" : "text-muted-foreground")}>{k}</span>
            <span className="h-2 overflow-hidden rounded-full bg-subtle">
              <span
                className={cn("block h-full rounded-full", k === d.chosen ? "bg-blue" : "bg-border-strong")}
                style={{ width: `${Math.max(2, v * 100)}%` }}
              />
            </span>
            <span className="tabular text-right font-mono">{v.toFixed(2)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function GateView({ d }: { d: GateDecision }) {
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <Badge tone={d.released ? "green" : "amber"} size="md">
          {d.released ? "Released" : "Withheld → deferred"}
        </Badge>
        <span className="text-muted-foreground">
          Risk target α = {d.alpha} · conformal threshold λ̂ = {d.lambda_hat.toFixed(2)}
        </span>
      </div>
      <div className="relative mt-4 h-2 rounded-full bg-subtle">
        <span className="absolute inset-y-0 left-0 rounded-full bg-red/25" style={{ width: `${d.lambda_hat * 100}%` }} />
        <span className="absolute inset-y-0 right-0 rounded-full bg-green/25" style={{ width: `${(1 - d.lambda_hat) * 100}%` }} />
        <span className="absolute -top-1.5 h-5 w-px bg-foreground" style={{ left: `${d.lambda_hat * 100}%` }} />
        <span className="absolute -top-5 -translate-x-1/2 font-mono text-[10px] text-muted-foreground" style={{ left: `${d.lambda_hat * 100}%` }}>
          λ̂
        </span>
        <span
          className={cn("absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-background shadow", d.released ? "bg-green" : "bg-amber")}
          style={{ left: `${d.r * 100}%` }}
        />
      </div>
      <div className="flex justify-between font-mono text-[10px] text-faint">
        <span>r = 0</span>
        <span>reliability score r = {d.r.toFixed(2)}</span>
        <span>1</span>
      </div>
    </div>
  );
}

export function StepDetail({ step }: { step: TraceStep }) {
  const signals = Object.entries(step.signals);
  return (
    <div className="grid gap-5">
      <div>
        <p className="text-xs text-muted-foreground">
          Step {step.order} · {STAGE_LABEL[step.stage]}
          {step.round > 0 ? ` · repair round ${step.round}` : ""}
        </p>
        <h3 className="mt-1 text-base font-semibold">{stepTitle(step)}</h3>
        <p className="mt-1 text-[13px] text-muted-foreground">{step.summary}</p>
      </div>
      {step.decision?.kind === "triage" && <TriageView d={step.decision} />}
      {step.decision?.kind === "gate" && <GateView d={step.decision} />}
      {signals.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-muted-foreground">Signals</p>
          <table className="w-full">
            <tbody>
              {signals.map(([k, v]) => (
                <SignalRow key={k} name={k} value={v} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {step.payload && Object.keys(step.payload).length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-muted-foreground">Payload</p>
          <CodeBlock value={step.payload} />
        </div>
      )}
    </div>
  );
}
