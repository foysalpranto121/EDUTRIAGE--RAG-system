import { Cpu, Database, ListOrdered, Server, Workflow } from "lucide-react";
import { useHealth } from "@/api/queries";
import type { QueueJob } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { Badge } from "@/components/ui/badge";
import { Callout, EmptyState, KeyValue, PageHeader, Progress, Skeleton, StatusDot } from "@/components/ui/misc";
import { cn, formatNumber, timeAgo } from "@/lib/utils";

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
                  { label: "Throughput", value: data.llm_server.tokens_per_second ? `${data.llm_server.tokens_per_second} tokens/s` : "—" },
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
