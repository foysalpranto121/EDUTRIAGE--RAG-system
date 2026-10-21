import * as React from "react";
import { Link, useSearchParams } from "react-router";
import { ChevronDown, GitCompareArrows } from "lucide-react";
import { useCompare, useExperiments } from "@/api/queries";
import type { Experiment, FailureType } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { ChartCard, GroupedBarChart, RiskCoverageChart, SERIES_COLORS } from "@/components/domain/charts";
import { METRIC_DEFS } from "@/components/domain/metrics";
import { FAILURE_LABEL, SystemKindBadge } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Checkbox, Select } from "@/components/ui/form-controls";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/menu";
import { Callout, EmptyState, PageHeader, Skeleton } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { EvidenceReadinessBadge, MockMetricsNotice, evidenceReadiness } from "./shared";

const MAX = 6;

function defaultSelection(list: Experiment[]) {
  const pick = ["edutriage", "B9", "B6", "B3"];
  return pick
    .map((k) => list.find((e) => e.system.key === k && e.status === "succeeded" && e.datasets.length > 1))
    .filter((e): e is Experiment => !!e)
    .map((e) => e.id);
}

export default function ComparePage() {
  usePageMeta([{ label: "Experiments", to: "/research/experiments" }, { label: "Compare" }]);
  const [params, setParams] = useSearchParams();
  const { data: all } = useExperiments();
  const candidates = (all ?? []).filter((e) => e.metrics);
  const fromUrl = (params.get("ids") ?? "").split(",").filter(Boolean);
  const [ids, setIds] = React.useState<string[]>(fromUrl);
  const [refId, setRefId] = React.useState<string | undefined>();

  React.useEffect(() => {
    if (!all) return;
    if (ids.length === 0) setIds(defaultSelection(all));
    else if (ids.length === 1 && fromUrl.length === 1) {
      const extra = defaultSelection(all).filter((x) => x !== ids[0]).slice(0, 3);
      setIds([...ids, ...extra]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all]);

  React.useEffect(() => {
    if (ids.length) setParams({ ids: ids.join(",") }, { replace: true });
    if (!refId || !ids.includes(refId)) {
      const baseline = (all ?? []).find((e) => ids.includes(e.id) && e.system.key === "B3");
      setRefId(baseline?.id ?? ids[ids.length - 1]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids]);

  const { data, isLoading } = useCompare(ids);
  const exps = data?.experiments ?? [];
  const ref = exps.find((e) => e.id === refId);
  const series = exps.map((e, i) => ({ key: e.id, name: e.system.key === e.system.name ? e.name : `${e.system.key} · ${e.system.name}`, color: SERIES_COLORS[i % SERIES_COLORS.length] }));
  const nonResearchExperiments = exps.filter((e) => !evidenceReadiness(e.metrics).researchReady);

  const best = (key: (typeof METRIC_DEFS)[number]) => {
    const vals = exps.map((e) => e.metrics?.[key.key]?.value).filter((v): v is number => v != null && !Number.isNaN(v));
    if (!vals.length) return null;
    return key.lowerIsBetter ? Math.min(...vals) : Math.max(...vals);
  };

  return (
    <PageContainer wide>
      <PageHeader
        title="Compare experiments"
        description="Side-by-side metrics, risk–coverage curves and failure types. Pick up to six experiments."
        actions={
          <Popover>
            <PopoverTrigger asChild>
              <Button variant="secondary">
                <GitCompareArrows />
                {ids.length} selected
                <ChevronDown />
              </Button>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-96 p-1">
              <p className="px-2 py-1.5 text-xs text-muted-foreground">Experiments with metrics</p>
              <div className="scrollbar-thin max-h-80 overflow-y-auto">
                {candidates.map((e) => {
                  const on = ids.includes(e.id);
                  return (
                    <label key={e.id} className={cn("flex cursor-pointer items-center gap-3 rounded-md px-2 py-2 text-[13px] hover:bg-hover", !on && ids.length >= MAX && "opacity-50")}>
                      <Checkbox
                        checked={on}
                        disabled={!on && ids.length >= MAX}
                        onCheckedChange={(v) => setIds((s) => (v ? [...s, e.id] : s.filter((x) => x !== e.id)))}
                      />
                      <span className="min-w-0 flex-1 truncate">{e.name}</span>
                      <SystemKindBadge kind={e.system.kind} />
                    </label>
                  );
                })}
              </div>
            </PopoverContent>
          </Popover>
        }
      />
      <MockMetricsNotice className="mt-6" />

      {nonResearchExperiments.length > 0 && (
        <Callout tone="amber" className="mt-4" title="This comparison includes development-only evidence">
          Do not report this comparison in the paper until these runs are research-ready: {nonResearchExperiments.map((e) => e.name).join(", ")}.
        </Callout>
      )}

      {ids.length === 0 ? (
        <EmptyState className="mt-6" icon={GitCompareArrows} title="Choose experiments to compare" description="Use the selector above, or open an experiment and click Compare." />
      ) : isLoading || !data ? (
        <Skeleton className="mt-6 h-96 w-full" />
      ) : (
        <>
          <div className="mt-6 flex flex-wrap items-center gap-2 text-[13px]">
            <span className="text-muted-foreground">Differences relative to</span>
            <Select size="sm" className="w-72" value={refId} onValueChange={setRefId} options={exps.map((e) => ({ value: e.id, label: e.name }))} aria-label="Reference experiment" />
          </div>
          <TableContainer className="mt-3">
            <Table>
              <THead>
                <TR>
                  <TH className="min-w-64">Experiment</TH>
                  {METRIC_DEFS.map((d) => (
                    <TH key={d.key} className="text-right" title={d.hint}>
                      {d.label}
                      {d.lowerIsBetter ? " ↓" : " ↑"}
                    </TH>
                  ))}
                </TR>
              </THead>
              <TBody>
                {exps.map((e, i) => (
                  <TR key={e.id}>
                    <TD>
                      <div className="flex items-center gap-2">
                        <span className="size-2.5 shrink-0 rounded-sm" style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }} />
                        <Link to={`/research/experiments/${e.id}`} className="truncate font-medium hover:underline">
                          {e.name}
                        </Link>
                        <EvidenceReadinessBadge metrics={e.metrics} />
                      </div>
                    </TD>
                    {METRIC_DEFS.map((d) => {
                      const v = e.metrics?.[d.key]?.value;
                      const r = ref?.metrics?.[d.key]?.value;
                      const isBest = v != null && v === best(d);
                      const delta = v != null && r != null && e.id !== ref?.id && !Number.isNaN(v) && !Number.isNaN(r) ? v - r : null;
                      const good = delta != null && (d.lowerIsBetter ? delta < 0 : delta > 0);
                      return (
                        <TD key={d.key} className="whitespace-nowrap text-right">
                          <span className={cn("tabular", isBest && "font-semibold")}>{v == null || Number.isNaN(v) ? "—" : d.format(v)}</span>
                          {delta != null && Math.abs(delta) > 1e-9 && (
                            <span className={cn("tabular ml-1.5 text-[11px]", good ? "text-green" : "text-red")}>
                              {delta > 0 ? "+" : "−"}
                              {d.key === "mean_latency_ms" ? `${(Math.abs(delta) / 1000).toFixed(1)}s` : d.format(Math.abs(delta)).replace("%", "")}
                            </span>
                          )}
                        </TD>
                      );
                    })}
                  </TR>
                ))}
              </TBody>
            </Table>
          </TableContainer>
          <p className="mt-2 text-xs text-faint">Bold marks the best value in each column. ↑ higher is better, ↓ lower is better.</p>

          <div className="mt-6 grid gap-4 xl:grid-cols-2">
            <ChartCard title="Risk–coverage" description="Harmful-response rate when only the most confident answers are released. Lower curves are better.">
              <RiskCoverageChart data={data.risk_coverage} series={series} />
            </ChartCard>
            <ChartCard title="Accuracy by slice" description="Where each system gains or loses.">
              <GroupedBarChart data={data.per_slice} xKey="slice" series={series} percent />
            </ChartCard>
          </div>
          <ChartCard className="mt-4" title="Harmful responses by failure type" description="Counts of harmful responses, grouped by the underlying failure.">
            <GroupedBarChart
              data={data.failure_types}
              xKey="failure_type"
              series={series}
              height={300}
              xFormatter={(v) => FAILURE_LABEL[v as FailureType] ?? v}
            />
          </ChartCard>
        </>
      )}
    </PageContainer>
  );
}
