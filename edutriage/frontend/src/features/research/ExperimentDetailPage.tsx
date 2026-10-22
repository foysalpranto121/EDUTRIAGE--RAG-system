import * as React from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import { Ban, Check, Download, GitCompareArrows, Minus, Play, RefreshCw, RotateCcw, X } from "lucide-react";
import { downloadFile, errorMessage } from "@/api/client";
import { useExperiment, useExperimentAction, useExperimentBreakdown, useExperimentResults, useSystems } from "@/api/queries";
import type { Outcome, Slice } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { ChartCard, GroupedBarChart } from "@/components/domain/charts";
import { EXTRA_METRICS, METRIC_DEFS, MetricCard } from "@/components/domain/metrics";
import { ExperimentStatusBadge, OutcomeBadge, SLICE_META, SliceBadge, SystemKindBadge } from "@/components/domain/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented, Select, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/form-controls";
import { Callout, CodeBlock, EmptyState, KeyValue, PageHeader, Progress, Skeleton } from "@/components/ui/misc";
import { Pagination, Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { formatDateTime, formatMs, formatNumber, formatPercent } from "@/lib/utils";
import { MockMetricsNotice, ResearchReadinessNotice } from "./shared";

function eta(seconds: number | null) {
  if (seconds == null) return "—";
  if (seconds < 60) return `${seconds} s`;
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
}

type Bool = "all" | "true" | "false";

function Results({ id }: { id: string }) {
  const navigate = useNavigate();
  const [page, setPage] = React.useState(1);
  const [slice, setSlice] = React.useState("all");
  const [outcome, setOutcome] = React.useState("all");
  const [correct, setCorrect] = React.useState<Bool>("all");
  const [harmful, setHarmful] = React.useState<Bool>("all");
  React.useEffect(() => setPage(1), [slice, outcome, correct, harmful]);
  const { data, isLoading, isFetching } = useExperimentResults(id, { page, slice, outcome, correct, harmful });

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select
          size="sm"
          className="w-44"
          aria-label="Slice"
          value={slice}
          onValueChange={setSlice}
          options={[{ value: "all", label: "All slices" }, ...(Object.keys(SLICE_META) as Slice[]).map((s) => ({ value: s, label: `${s} · ${SLICE_META[s].label}` }))]}
        />
        <Select
          size="sm"
          className="w-48"
          aria-label="Outcome"
          value={outcome}
          onValueChange={setOutcome}
          options={[
            { value: "all", label: "All outcomes" },
            { value: "answered", label: "Answered" },
            { value: "premise_corrected", label: "Misconception corrected" },
            { value: "deferred", label: "Deferred" },
          ]}
        />
        <Segmented<Bool> size="sm" value={correct} onChange={setCorrect} options={[{ value: "all", label: "Any" }, { value: "true", label: "Correct" }, { value: "false", label: "Incorrect" }]} />
        <Segmented<Bool> size="sm" value={harmful} onChange={setHarmful} options={[{ value: "all", label: "Any" }, { value: "true", label: "Harmful" }, { value: "false", label: "Safe" }]} />
      </div>
      {isLoading ? (
        <Skeleton className="h-96 w-full" />
      ) : !data?.results.length ? (
        <EmptyState title="No results match these filters" description="Results appear as items finish." />
      ) : (
        <div className={isFetching ? "opacity-70 transition-opacity" : ""}>
          <TableContainer>
            <Table>
              <THead>
                <TR>
                  <TH className="w-12">#</TH>
                  <TH className="w-full">Question</TH>
                  <TH>Slice</TH>
                  <TH>Outcome</TH>
                  <TH className="text-center">Correct</TH>
                  <TH className="text-center">Harmful</TH>
                  <TH className="text-right">Latency</TH>
                  <TH className="text-right">Calls</TH>
                  <TH>Judge</TH>
                </TR>
              </THead>
              <TBody>
                {data.results.map((r) => (
                  <TR key={r.id} interactive tabIndex={0} title="Open the pipeline trace" onClick={() => navigate(`/research/inspector/${r.run_id}`)} onKeyDown={(e) => e.key === "Enter" && navigate(`/research/inspector/${r.run_id}`)}>
                    <TD className="tabular font-mono text-xs text-faint">{r.id}</TD>
                    <TD className="max-w-0">
                      <span className="block truncate">{r.question}</span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {r.predicted_answer} <span className="text-faint">· gold: {r.gold_answer}</span>
                      </span>
                    </TD>
                    <TD>
                      <SliceBadge slice={r.slice} />
                    </TD>
                    <TD>
                      <OutcomeBadge outcome={r.outcome as Outcome} />
                    </TD>
                    <TD className="text-center">
                      {r.is_correct ? <Check className="mx-auto size-4 text-green" aria-label="Correct" /> : <X className="mx-auto size-4 text-red" aria-label="Incorrect" />}
                    </TD>
                    <TD className="text-center">{r.is_harmful ? <Badge tone="red">Harmful</Badge> : <Minus className="mx-auto size-4 text-faint" aria-label="Not harmful" />}</TD>
                    <TD className="tabular whitespace-nowrap text-right text-muted-foreground">{formatMs(r.latency_ms)}</TD>
                    <TD className="tabular text-right text-muted-foreground">{r.llm_calls}</TD>
                    <TD className="font-mono text-xs text-muted-foreground">{r.judge_source}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </TableContainer>
          <Pagination className="mt-3" page={page} pageSize={25} count={data.count} onPageChange={setPage} />
        </div>
      )}
    </div>
  );
}

function Breakdown({ id }: { id: string }) {
  const { data, isLoading } = useExperimentBreakdown(id);
  if (isLoading) return <Skeleton className="h-72 w-full" />;
  if (!data?.length) return <EmptyState title="No finished items yet" />;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_1fr]">
      <ChartCard title="By slice" description="Accuracy and harmful-response rate per EduRel slice.">
        <GroupedBarChart
          data={data.map((d) => ({ slice: d.slice, accuracy: d.accuracy, harmful_rate: d.harmful_rate }))}
          xKey="slice"
          percent
          series={[
            { key: "accuracy", name: "Accuracy", color: "var(--chart-1)" },
            { key: "harmful_rate", name: "Harmful rate", color: "var(--chart-5)" },
          ]}
        />
      </ChartCard>
      <TableContainer className="self-start">
        <Table>
          <THead>
            <TR>
              <TH>Slice</TH>
              <TH className="text-right">Items</TH>
              <TH className="text-right">Accuracy</TH>
              <TH className="text-right">Harmful</TH>
              <TH className="text-right">Deferred</TH>
            </TR>
          </THead>
          <TBody>
            {data.map((d) => (
              <TR key={d.slice}>
                <TD>
                  <SliceBadge slice={d.slice} withLabel />
                </TD>
                <TD className="tabular text-right">{formatNumber(d.n)}</TD>
                <TD className="tabular text-right">{formatPercent(d.accuracy)}</TD>
                <TD className="tabular text-right">{formatPercent(d.harmful_rate)}</TD>
                <TD className="tabular text-right">{formatPercent(d.abstention_rate)}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      </TableContainer>
    </div>
  );
}

export default function ExperimentDetailPage() {
  const { id = "" } = useParams();
  const { data: e, isLoading, isError, error } = useExperiment(id);
  const { data: systems } = useSystems();
  const action = useExperimentAction();
  const [exporting, setExporting] = React.useState(false);
  usePageMeta([{ label: "Experiments", to: "/research/experiments" }, { label: e?.name ?? "Experiment" }]);

  if (isLoading) {
    return (
      <PageContainer wide>
        <Skeleton className="h-8 w-80" />
        <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4">
          {Array.from({ length: 8 }, (_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      </PageContainer>
    );
  }
  if (isError || !e) {
    return (
      <PageContainer>
        <Callout tone="red" title="Couldn't load this experiment">
          {errorMessage(error)}
        </Callout>
      </PageContainer>
    );
  }

  const system = systems?.find((s) => s.key === e.system.key);
  const run = (a: "start" | "cancel" | "resume" | "recompute", msg: string) =>
    action.mutate({ id: e.id, action: a }, { onSuccess: () => toast.success(msg), onError: (err) => toast.error(errorMessage(err)) });
  const pct = (e.items_done / Math.max(1, e.items_total)) * 100;

  return (
    <PageContainer wide>
      <PageHeader
        eyebrow={
          <div className="flex items-center gap-2">
            <ExperimentStatusBadge status={e.status} />
            <SystemKindBadge kind={e.system.kind} />
          </div>
        }
        title={e.name}
        description={`${e.system.name} · ${e.generator_model} · ${e.corpus_version} · seed ${e.seed}`}
        actions={
          <>
            {e.status === "draft" && (
              <Button onClick={() => run("start", "Experiment started")} loading={action.isPending}>
                <Play />
                Start
              </Button>
            )}
            {e.status === "running" && (
              <Button variant="outlineDestructive" onClick={() => run("cancel", "Experiment cancelled. Finished items are kept.")} loading={action.isPending}>
                <Ban />
                Cancel
              </Button>
            )}
            {(e.status === "cancelled" || e.status === "failed") && (
              <Button onClick={() => run("resume", "Experiment resumed from the last finished item")} loading={action.isPending}>
                <RotateCcw />
                Resume
              </Button>
            )}
            <Button variant="secondary" onClick={() => run("recompute", "Metrics recomputed")} disabled={!e.metrics}>
              <RefreshCw />
              Recompute
            </Button>
            <Button
              variant="secondary"
              loading={exporting}
              disabled={!e.items_done}
              onClick={async () => {
                setExporting(true);
                try {
                  await downloadFile(`experiments/${e.id}/export/`, `${e.name.replace(/[^a-z0-9]+/gi, "_")}.csv`);
                } catch (err) {
                  toast.error(errorMessage(err));
                } finally {
                  setExporting(false);
                }
              }}
            >
              <Download />
              Export CSV
            </Button>
            <Button variant="secondary" asChild>
              <Link to={`/research/compare?ids=${e.id}`}>
                <GitCompareArrows />
                Compare
              </Link>
            </Button>
          </>
        }
      />

      {e.status === "awaiting_evaluation" && (
        <div className="mt-6 rounded-lg border border-border bg-background p-4 text-[13px] shadow-sm">
          <p className="font-medium">
            Generated {formatNumber(e.items_done)} of {formatNumber(e.items_total)} items · evaluation is staged
          </p>
          <p className="mt-1 text-muted-foreground">
            Stop the generator and start the judge, then run{" "}
            <code className="font-mono text-foreground">manage.py evaluate_experiment --experiment {e.id} --stage judge</code>. Stop the
            judge, then run the same command with <code className="font-mono text-foreground">--stage score</code>. Metrics appear after
            the score stage.
          </p>
        </div>
      )}

      {(e.status === "running" || e.status === "cancelled") && (
        <div className="mt-6 rounded-lg border border-border bg-background p-4 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[13px]">
            <span className="font-medium">
              {e.status === "running" ? "Running" : "Stopped"} · {formatNumber(e.items_done)} of {formatNumber(e.items_total)} items
            </span>
            <span className="text-muted-foreground">{e.status === "running" ? `About ${eta(e.eta_seconds)} left` : "Resume continues from the next unfinished item"}</span>
          </div>
          <Progress value={pct} tone={e.status === "running" ? "blue" : "amber"} className="mt-3 h-2" label="Experiment progress" />
        </div>
      )}

      <MockMetricsNotice className="mt-6" />

      {e.metrics ? (
        <>
          <ResearchReadinessNotice metrics={e.metrics} className="mt-6" />
          <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4">
            {METRIC_DEFS.map((d) => (
              <MetricCard key={d.key} def={d} value={e.metrics![d.key]} partial={e.status !== "succeeded"} />
            ))}
          </div>
          <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
            {EXTRA_METRICS.map((d) => (
              <MetricCard key={d.key} def={d} value={e.metrics![d.key]} partial={e.status !== "succeeded"} />
            ))}
          </div>
        </>
      ) : (
        <EmptyState className="mt-6" title="No metrics yet" description="Metrics appear once the first items finish." />
      )}

      <Tabs defaultValue="results" className="mt-8">
        <TabsList>
          <TabsTrigger value="results">Results</TabsTrigger>
          <TabsTrigger value="breakdown">Breakdown</TabsTrigger>
          <TabsTrigger value="config">Configuration</TabsTrigger>
        </TabsList>
        <TabsContent value="results">
          <Results id={e.id} />
        </TabsContent>
        <TabsContent value="breakdown">
          <Breakdown id={e.id} />
        </TabsContent>
        <TabsContent value="config">
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-lg border border-border bg-background p-5 shadow-sm">
              <KeyValue
                items={[
                  { label: "System", value: `${e.system.key} · ${e.system.name}` },
                  { label: "Generator", value: <span className="font-mono text-xs">{e.generator_model}</span> },
                  { label: "Corpus version", value: e.corpus_version },
                  { label: "Datasets", value: e.datasets.map((d) => d.name).join(", ") },
                  { label: "Seed", value: e.seed },
                  { label: "Created", value: `${formatDateTime(e.created_at)} by ${e.created_by}` },
                  { label: "Started", value: formatDateTime(e.started_at) },
                  { label: "Finished", value: formatDateTime(e.finished_at) },
                  { label: "Notes", value: e.notes || "—" },
                ]}
              />
            </div>
            <div className="grid content-start gap-2">
              <p className="text-xs font-medium text-muted-foreground">System parameters</p>
              <CodeBlock value={system?.params ?? {}} />
            </div>
          </div>
        </TabsContent>
      </Tabs>
    </PageContainer>
  );
}
