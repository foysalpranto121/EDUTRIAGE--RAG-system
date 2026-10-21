import * as React from "react";
import { Link, useNavigate } from "react-router";
import { FlaskConical, GitCompareArrows, Plus } from "lucide-react";
import { useExperiments } from "@/api/queries";
import type { ExperimentStatus } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { ExperimentStatusBadge, SliceBadge, SystemKindBadge } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/form-controls";
import { EmptyState, PageHeader, Progress, Skeleton } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { formatMs, formatNumber, formatPercent, timeAgo } from "@/lib/utils";
import { EvidenceReadinessBadge, MockMetricsNotice } from "./shared";

type Filter = "all" | ExperimentStatus;

export default function ExperimentsPage() {
  usePageMeta([{ label: "Experiments" }]);
  const [status, setStatus] = React.useState<Filter>("all");
  const { data, isLoading } = useExperiments({ status });
  const navigate = useNavigate();

  return (
    <PageContainer wide>
      <PageHeader
        title="Experiments"
        description="Batch runs of a system over EduRel datasets. Each item becomes a pipeline run you can inspect."
        actions={
          <>
            <Button variant="secondary" asChild>
              <Link to="/research/compare">
                <GitCompareArrows />
                Compare
              </Link>
            </Button>
            <Button asChild>
              <Link to="/research/experiments/new">
                <Plus />
                New experiment
              </Link>
            </Button>
          </>
        }
      />
      <MockMetricsNotice className="mt-6" />
      <div className="mt-6 flex items-center justify-between gap-3">
        <Segmented<Filter>
          value={status}
          onChange={setStatus}
          options={[
            { value: "all", label: "All" },
            { value: "running", label: "Running" },
            { value: "succeeded", label: "Completed" },
            { value: "cancelled", label: "Cancelled" },
            { value: "draft", label: "Draft" },
          ]}
        />
        {data && <span className="text-[13px] text-muted-foreground">{data.length} experiments</span>}
      </div>
      <div className="mt-4">
        {isLoading ? (
          <Skeleton className="h-96 w-full" />
        ) : !data?.length ? (
          <EmptyState
            icon={FlaskConical}
            title="No experiments here"
            description="Create an experiment to run a system over one or more datasets."
            action={
              <Button asChild>
                <Link to="/research/experiments/new">New experiment</Link>
              </Button>
            }
          />
        ) : (
          <TableContainer>
            <Table>
              <THead>
                <TR>
                  <TH className="min-w-72">Experiment</TH>
                  <TH>Slices</TH>
                  <TH>Status</TH>
                  <TH>Evidence</TH>
                  <TH className="text-right">Accuracy</TH>
                  <TH className="text-right">Harmful</TH>
                  <TH className="text-right">Coverage</TH>
                  <TH className="text-right">Latency</TH>
                  <TH className="text-right">Created</TH>
                </TR>
              </THead>
              <TBody>
                {data.map((e) => (
                  <TR key={e.id} interactive tabIndex={0} onClick={() => navigate(`/research/experiments/${e.id}`)} onKeyDown={(ev) => ev.key === "Enter" && navigate(`/research/experiments/${e.id}`)}>
                    <TD>
                      <div className="flex items-center gap-2">
                        <span className="font-medium">{e.name}</span>
                        <SystemKindBadge kind={e.system.kind} />
                      </div>
                      <p className="mt-0.5 font-mono text-xs text-muted-foreground">
                        {e.system.key} · {e.generator_model}
                      </p>
                    </TD>
                    <TD>
                      <div className="flex flex-wrap gap-1">
                        {Array.from(new Set(e.datasets.map((d) => d.slice))).map((s) => (
                          <SliceBadge key={s} slice={s} />
                        ))}
                      </div>
                    </TD>
                    <TD>
                      <div className="grid w-36 gap-1.5">
                        <ExperimentStatusBadge status={e.status} />
                        {(e.status === "running" || e.status === "cancelled") && (
                          <>
                            <Progress value={(e.items_done / Math.max(1, e.items_total)) * 100} tone={e.status === "running" ? "blue" : "amber"} label="Experiment progress" />
                            <span className="tabular text-[11px] text-muted-foreground">
                              {formatNumber(e.items_done)} / {formatNumber(e.items_total)}
                            </span>
                          </>
                        )}
                      </div>
                    </TD>
                    <TD>
                      {e.metrics ? <EvidenceReadinessBadge metrics={e.metrics} /> : <span className="text-xs text-faint">Not measured</span>}
                    </TD>
                    <TD className="tabular text-right">{formatPercent(e.metrics?.accuracy.value)}</TD>
                    <TD className="tabular text-right">{formatPercent(e.metrics?.harmful_rate.value)}</TD>
                    <TD className="tabular text-right">{formatPercent(e.metrics?.coverage.value)}</TD>
                    <TD className="tabular text-right">{formatMs(e.metrics?.mean_latency_ms.value)}</TD>
                    <TD className="whitespace-nowrap text-right text-muted-foreground">{timeAgo(e.created_at)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </TableContainer>
        )}
      </div>
    </PageContainer>
  );
}
