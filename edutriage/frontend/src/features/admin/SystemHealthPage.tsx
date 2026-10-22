import { Cpu, Database, Gauge, ListOrdered, Server, Workflow } from "lucide-react";
import { useHealth } from "@/api/queries";
import type { PilotMeasurement, QueueJob, RecentRunsPerformance } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { Badge } from "@/components/ui/badge";
import { Callout, EmptyState, KeyValue, PageHeader, Progress, Skeleton, StatusDot } from "@/components/ui/misc";
import { cn, formatMs, formatNumber, formatPercent, timeAgo } from "@/lib/utils";

function Panel({ icon: Icon, title, status, children }: { icon: typeof Cpu; title: string; status: { tone: "green" | "amber" | "red" | "gray"; label: string }; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-border bg-background p-5 shadow-sm">
      <div className="mb-4 flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-[15px] font-semibold">
          <Icon className="size-4 text-muted-foreground" />
          {title}
        </h2>
        <span className="inline-flex items-center gap-2 text-xs font-medium">
          <StatusDot tone={status.tone} pulse={status.tone === "green"} />
          {status.label}
        </span>
      </div>
      {children}
    </section>
  );
}

const JOB_LABEL: Record<QueueJob["kind"], string> = {
  question: "Student question",
  experiment_batch: "Experiment batch",
  index_build: "Index build",
  ingestion: "Textbook import",
  metrics: "Metrics",
};

function JobRow({ job, running }: { job: QueueJob; running?: boolean }) {
  return (
    <li className="flex items-center gap-3 py-2.5">
      <span className={cn("size-2 shrink-0 rounded-full", running ? "animate-pulse-dot bg-blue" : "bg-border-strong")} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13px] font-medium">{job.label}</p>
        <p className="text-xs text-muted-foreground">
          {JOB_LABEL[job.kind]} · queued {timeAgo(job.enqueued_at)}
        </p>
      </div>
      <Badge tone={job.priority === "high" ? "blue" : "gray"}>{job.priority === "high" ? "High priority" : "Normal"}</Badge>
    </li>
  );
}

function range(values: [number, number] | null, unit: string) {
  return values ? `proposal ${values[0]}–${values[1]} ${unit}` : null;
}

function Measured({ value, note }: { value: string; note?: string | null }) {
  return (
    <span className="tabular">
      {value}
      {note && <span className="ml-2 text-xs font-normal text-muted-foreground">{note}</span>}
    </span>
  );
}

function PilotFigures({ pilot }: { pilot: PilotMeasurement | null }) {
  if (!pilot) {
    return (
      <p className="text-[13px] text-muted-foreground">
        No pilot yet. With the generator server running, run <span className="font-mono text-xs">manage.py pilot_generator --rounds 3 --attest</span>.
      </p>
    );
  }
  const vramGb = pilot.peak_vram_mb != null ? pilot.peak_vram_mb / 1024 : null;
  return (
    <div className="grid gap-3">
      <p className="flex flex-wrap items-center gap-2 text-[13px] font-medium">
        {pilot.model ?? "Unknown model"}
        <Badge tone={pilot.attested ? "green" : "amber"}>{pilot.attested ? "Weights attested" : "Not attested"}</Badge>
      </p>
      <KeyValue
        items={[
          {
            label: "Generated tokens/s",
            value: <Measured value={formatNumber(pilot.generated_tokens_per_second, 1)} note={range(pilot.estimate_tokens_per_second, "tokens/s")} />,
          },
          { label: "Draft latency p50 · p95", value: <Measured value={`${formatMs(pilot.draft_latency_p50_ms)} · ${formatMs(pilot.draft_latency_p95_ms)}`} /> },
          {
            label: "Peak VRAM (device)",
            value: <Measured value={vramGb != null ? `${formatNumber(vramGb, 2)} GB` : "—"} note={range(pilot.estimate_vram_gb, "GB")} />,
          },
          { label: "Calls", value: <Measured value={`${formatNumber(pilot.calls)} · ${formatNumber(pilot.errors)} errors · ${formatPercent(pilot.json_valid_rate, 0)} valid JSON`} /> },
        ]}
      />
      <p className="text-xs text-muted-foreground">
        {pilot.date ?? "Undated"} · llama.cpp {pilot.build ?? "unknown build"} · <span className="font-mono">{pilot.file}</span>. A pilot measurement, not a benchmark result.
      </p>
    </div>
  );
}

function RecentRunFigures({ runs }: { runs: RecentRunsPerformance | null }) {
  if (!runs) {
    return <p className="text-[13px] text-muted-foreground">No real-pipeline runs yet. Mock runs are not counted.</p>;
  }
  return (
    <div className="grid gap-3">
      <KeyValue
        items={[
          { label: "Latency p50 · p95", value: <Measured value={`${formatMs(runs.latency_p50_ms)} · ${formatMs(runs.latency_p95_ms)}`} /> },
          { label: "Throughput", value: <Measured value={runs.tokens_per_second != null ? `${formatNumber(runs.tokens_per_second, 1)} tokens/s` : "—"} /> },
          { label: "Peak VRAM (device)", value: <Measured value={runs.peak_vram_mb != null ? `${formatNumber(runs.peak_vram_mb)} MB` : "Not measured"} /> },
        ]}
      />
      <p className="text-xs text-muted-foreground">
        The last {runs.n} successful real runs, end to end: retrieval, verifiers and repairs included, so throughput is below the generator's own speed.
      </p>
    </div>
  );
}

export default function SystemHealthPage() {
  usePageMeta([{ label: "System health" }]);
  const { data, isLoading, isError, dataUpdatedAt } = useHealth();

  return (
    <PageContainer>
      <PageHeader title="System health" description="The services behind the tutor on this laptop. Refreshes every 5 seconds." />
      {isError && <Callout tone="red" className="mt-6" title="The API is not responding" />}
      {isLoading || !data ? (
        <div className="mt-6 grid gap-4 md:grid-cols-2">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-40" />
          ))}
        </div>
      ) : (
        <>
          {data.mock && (
            <Callout tone="amber" className="mt-6" title="Mock mode">
              The values below are simulated by the in-browser mock API. Connect the Django backend to see the real services.
            </Callout>
          )}
          <div className="mt-6 grid gap-4 md:grid-cols-2">
            <Panel icon={Database} title="Database" status={data.database.status === "ok" ? { tone: "green", label: "Healthy" } : { tone: "red", label: "Down" }}>
              <KeyValue
                items={[
                  { label: "Engine", value: data.database.engine },
                  { label: "Query latency", value: `${data.database.latency_ms} ms` },
                  { label: "Size", value: `${formatNumber(data.database.size_mb)} MB` },
                ]}
              />
            </Panel>
            <Panel icon={Workflow} title="Job worker" status={data.worker.status === "online" ? { tone: "green", label: "Online" } : { tone: "red", label: "Offline" }}>
              <KeyValue
                items={[
                  { label: "Queue", value: "Huey · one thread (single GPU)" },
                  { label: "Concurrency", value: data.worker.concurrency },
                  { label: "Last heartbeat", value: timeAgo(data.worker.last_heartbeat) },
                ]}
              />
            </Panel>
            <Panel
              icon={Server}
              title="LLM server"
              status={
                data.llm_server.status === "online"
                  ? { tone: "green", label: "Online" }
                  : data.llm_server.status === "not_started"
                    ? { tone: "gray", label: "Not started" }
                    : { tone: "red", label: "Offline" }
              }
            >
              <KeyValue
                items={[
                  { label: "Endpoint", value: <span className="font-mono text-xs">{data.llm_server.base_url}</span> },
                  { label: "Model", value: data.llm_server.model ?? "—" },
                  { label: "Throughput (real runs)", value: data.llm_server.tokens_per_second ? `${data.llm_server.tokens_per_second} tokens/s` : "—" },
                ]}
              />
              {data.llm_server.status === "not_started" && (
                <p className="mt-4 text-xs text-muted-foreground">Start llama-server when the real pipeline is enabled (implementation plan, Phase 8).</p>
              )}
            </Panel>
            <Panel icon={Cpu} title="GPU" status={data.gpu ? { tone: "green", label: "Detected" } : { tone: "gray", label: "Not detected" }}>
              {data.gpu ? (
                <div className="grid gap-3">
                  <p className="text-[13px] font-medium">{data.gpu.name}</p>
                  <Progress value={(data.gpu.vram_used_mb / data.gpu.vram_total_mb) * 100} tone={data.gpu.vram_used_mb / data.gpu.vram_total_mb > 0.9 ? "red" : "blue"} className="h-2" label="VRAM used" />
                  <p className="tabular text-xs text-muted-foreground">
                    {formatNumber(data.gpu.vram_used_mb)} MB of {formatNumber(data.gpu.vram_total_mb)} MB VRAM in use
                  </p>
                </div>
              ) : (
                <p className="text-[13px] text-muted-foreground">No GPU reported.</p>
              )}
            </Panel>
          </div>
          <section className="mt-4 rounded-lg border border-border bg-background p-5 shadow-sm" aria-labelledby="measured-performance">
            <h2 id="measured-performance" className="mb-4 flex items-center gap-2 text-[15px] font-semibold">
              <Gauge className="size-4 text-muted-foreground" />
              Measured performance
            </h2>
            <div className="grid gap-6 md:grid-cols-2">
              <div>
                <h3 className="mb-3 text-[13px] font-semibold text-muted-foreground">Generator pilot</h3>
                <PilotFigures pilot={data.performance?.pilot ?? null} />
              </div>
              <div>
                <h3 className="mb-3 text-[13px] font-semibold text-muted-foreground">Recent real runs</h3>
                <RecentRunFigures runs={data.performance?.recent_runs ?? null} />
              </div>
            </div>
          </section>
          <section className="mt-4 rounded-lg border border-border bg-background p-5 shadow-sm">
            <h2 className="mb-2 flex items-center gap-2 text-[15px] font-semibold">
              <ListOrdered className="size-4 text-muted-foreground" />
              Job queue
            </h2>
            {!data.queue.running && !data.queue.waiting.length ? (
              <EmptyState className="py-8" title="The queue is empty" description="Jobs appear here while questions and experiments run." />
            ) : (
              <ul className="divide-y divide-border">
                {data.queue.running && <JobRow job={data.queue.running} running />}
                {data.queue.waiting.map((j) => (
                  <JobRow key={j.id} job={j} />
                ))}
              </ul>
            )}
          </section>
          <p className="mt-3 text-right text-xs text-faint">Updated {timeAgo(new Date(dataUpdatedAt).toISOString())}</p>
        </>
      )}
    </PageContainer>
  );
}
