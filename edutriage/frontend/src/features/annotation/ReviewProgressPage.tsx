import * as React from "react";
import { Link, useParams } from "react-router";
import { AlertTriangle, ArrowLeft, CheckCircle2, CircleDashed, Clock, Pause, Play, XCircle, type LucideIcon } from "lucide-react";
import type { AuditState, CampaignProgress, CampaignStage } from "@/api/types";
import { useCampaignProgress } from "@/api/queries";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { BarList, ChartCard } from "@/components/domain/charts";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/menu";
import { Callout, PageHeader, Progress, Skeleton, Stat, StatusDot } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { cn, formatHours, formatNumber, formatPercent, timeAgo } from "@/lib/utils";
import { TaskTypeBadge } from "./shared";

/**
 * Item stages in workflow order; color follows the stage, never its rank.  "Not started" is the
 * empty track, not a segment.  Rejection excludes an unusable question - routine quality control,
 * not an error - so it is purple: red beside green failed the deuteranopia check (ΔE 5.6).
 */
const STAGE_META: Record<CampaignStage, { label: string; color: string }> = {
  not_started: { label: "Not started", color: "var(--subtle)" },
  partly_reviewed: { label: "Partly reviewed", color: "var(--chart-6)" },
  awaiting_adjudication: { label: "Awaiting adjudication", color: "var(--amber)" },
  approved: { label: "Approved", color: "var(--green)" },
  rejected: { label: "Rejected (excluded)", color: "var(--purple)" },
  confirmed: { label: "Confirmed out of syllabus", color: "var(--green)" },
  not_unanimous: { label: "Not unanimous", color: "var(--purple)" },
};

const REVIEW_STAGES: CampaignStage[] = ["not_started", "partly_reviewed", "awaiting_adjudication", "approved", "rejected"];
const CHECK_STAGES: CampaignStage[] = ["not_started", "partly_reviewed", "confirmed", "not_unanimous"];

const AUDIT_STATE: Record<AuditState, { label: string; tone: "gray" | "green" | "amber" | "red"; icon: LucideIcon }> = {
  not_started: { label: "Not started", tone: "gray", icon: CircleDashed },
  too_early: { label: "Too early to judge", tone: "gray", icon: Clock },
  on_track: { label: "On track", tone: "green", icon: CheckCircle2 },
  at_risk: { label: "Above the limit so far", tone: "amber", icon: AlertTriangle },
  passed: { label: "Passed", tone: "green", icon: CheckCircle2 },
  failed: { label: "Failed: review the slice in full", tone: "red", icon: XCircle },
};

/** One stacked bar of items by stage, with a 2px surface gap between segments and a count legend. */
function StageBar({ progress }: { progress: CampaignProgress }) {
  const order = progress.task.type === "dataset_review" ? REVIEW_STAGES : CHECK_STAGES;
  const total = Math.max(1, progress.totals.items);
  const present = order.filter((stage) => stage !== "not_started" && (progress.stages[stage] ?? 0) > 0);
  return (
    <div>
      <div
        className="flex h-3 w-full gap-[2px] overflow-hidden rounded-full bg-subtle"
        role="img"
        aria-label={present.map((s) => `${STAGE_META[s].label}: ${progress.stages[s]}`).join(", ")}
      >
        {present.map((stage) => {
          const count = progress.stages[stage] ?? 0;
          return (
            <Tooltip key={stage} content={`${STAGE_META[stage].label}: ${formatNumber(count)} (${formatPercent(count / total)})`}>
              <div className="h-full min-w-[3px]" style={{ width: `${(count / total) * 100}%`, background: STAGE_META[stage].color }} />
            </Tooltip>
          );
        })}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-xs text-muted-foreground">
        {order.map((stage) => (
          <li key={stage} className="flex items-center gap-1.5">
            <span
              className={cn("size-2.5 rounded-sm", stage === "not_started" && "border border-border-strong")}
              style={{ background: STAGE_META[stage].color }}
              aria-hidden
            />
            {STAGE_META[stage].label}
            <span className="tabular font-medium text-foreground">{formatNumber(progress.stages[stage] ?? 0)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Running audit error rate on a 0-30% track, with the release limit marked. */
function AuditMeter({ rate, threshold }: { rate: number | null; threshold: number }) {
  const max = 0.3;
  const position = (value: number) => `${(Math.min(value, max) / max) * 100}%`;
  return (
    <div className="relative h-2 w-full rounded-full bg-subtle" role="img" aria-label={`Error rate ${formatPercent(rate)}, limit ${formatPercent(threshold, 0)}`}>
      {rate != null && (
        <div
          className="absolute inset-y-0 left-0 rounded-full"
          style={{ width: position(rate), background: rate > threshold ? "var(--amber)" : "var(--green)" }}
        />
      )}
      <div className="absolute -inset-y-1 w-0.5 bg-foreground" style={{ left: position(threshold) }} aria-hidden />
    </div>
  );
}

function LiveIndicator({ live, updatedAt, fetching }: { live: boolean; updatedAt: number; fetching: boolean }) {
  const [, tick] = React.useState(0);
  React.useEffect(() => {
    const timer = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = updatedAt ? Math.max(0, Math.round((Date.now() - updatedAt) / 1000)) : null;
  return (
    <span className="inline-flex items-center gap-2 text-xs text-muted-foreground" aria-live="polite">
      <StatusDot tone={live ? "green" : "gray"} pulse={live && fetching} />
      {live ? "Live" : "Paused"}
      {seconds != null && <span className="tabular">· updated {seconds < 2 ? "just now" : `${seconds}s ago`}</span>}
    </span>
  );
}

export default function ReviewProgressPage() {
  const { taskId } = useParams();
  const id = Number(taskId);
  const [live, setLive] = React.useState(true);
  const { data: progress, isLoading, isError, dataUpdatedAt, isFetching } = useCampaignProgress(id, live);
  usePageMeta([
    { label: "Annotation tasks", to: "/research/annotation" },
    { label: progress?.task.title ?? "Task", to: `/research/annotation/${id}` },
    { label: "Live progress" },
  ]);

  if (isLoading) {
    return (
      <PageContainer wide>
        <Skeleton className="h-8 w-72" />
        <Skeleton className="mt-6 h-28 w-full" />
        <Skeleton className="mt-6 h-72 w-full" />
      </PageContainer>
    );
  }
  if (isError || !progress) {
    return (
      <PageContainer wide>
        <Callout tone="red" icon={XCircle} title="Progress is unavailable">
          The live progress of this task could not be loaded.
        </Callout>
      </PageContainer>
    );
  }

  const { totals, throughput, stages } = progress;
  const review = progress.task.type === "dataset_review";
  const finished = review ? (stages.approved ?? 0) + (stages.rejected ?? 0) : (stages.confirmed ?? 0) + (stages.not_unanimous ?? 0);
  const eta =
    throughput.remaining_reviews === 0 ? "Done" : throughput.eta_hours != null ? `~${formatHours(throughput.eta_hours)}` : "—";

  return (
    <PageContainer wide>
      <PageHeader
        eyebrow={
          <div className="flex items-center gap-3">
            <TaskTypeBadge type={progress.task.type} />
            <Badge tone={progress.task.status === "active" ? "green" : "gray"} dot>
              {progress.task.status}
            </Badge>
            <LiveIndicator live={live} updatedAt={dataUpdatedAt} fetching={isFetching} />
          </div>
        }
        title="Review progress"
        description={progress.task.title}
        actions={
          <>
            <Button variant="secondary" onClick={() => setLive((value) => !value)} aria-pressed={!live}>
              {live ? <Pause /> : <Play />}
              {live ? "Pause updates" : "Resume updates"}
            </Button>
            <Button variant="secondary" asChild>
              <Link to={`/research/annotation/${id}`}>
                <ArrowLeft />
                Task
              </Link>
            </Button>
          </>
        }
      />

      <div className="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label={review ? "Adjudicated" : "Checked twice"}
          value={`${formatPercent(finished / Math.max(1, totals.items), 0)}`}
          hint={`${formatNumber(finished)} of ${formatNumber(totals.items)} questions`}
        />
        <Stat
          label="Reviews done"
          value={formatNumber(totals.reviews_done)}
          hint={`of ${formatNumber(totals.reviews_needed)} needed (${progress.required_reviewers} per question)`}
        />
        <Stat
          label={review ? "Awaiting adjudication" : "Partly checked"}
          value={formatNumber(review ? stages.awaiting_adjudication ?? 0 : stages.partly_reviewed ?? 0)}
          hint={review ? "Reviewed twice; a researcher decides" : "One check so far"}
        />
        <Stat
          label="Estimated finish"
          value={eta}
          hint={
            throughput.last_24h
              ? `${formatNumber(throughput.per_hour_24h, 1)} reviews/hour over 24 h · ${throughput.last_hour} in the last hour`
              : "No reviews in the last 24 hours"
          }
        />
      </div>

      <ChartCard className="mt-6" title="Questions by stage" description={`${formatNumber(totals.items)} questions in this task`}>
        <StageBar progress={progress} />
      </ChartCard>

      <div className="mt-6">
        {progress.export_ready ? (
          <Callout tone="green" icon={CheckCircle2} title="Ready for the next step">
            {review
              ? "Every question is adjudicated and the audit passed. Build the release with build_edurel_release."
              : "Every question has two checks. The far set can enter the release build."}
          </Callout>
        ) : (
          <Callout tone="amber" icon={Clock} title="Not ready to export yet">
            {progress.blockers.join("; ")}.
          </Callout>
        )}
      </div>

      {progress.audit && progress.audit.length > 0 && (
        <ChartCard
          className="mt-6"
          title="S1/S2 audit"
          description="The release pool keeps its upstream answers only if each slice's audit error rate is at most 10%."
        >
          <div className="grid gap-5 md:grid-cols-2">
            {progress.audit.map((row) => {
              const state = AUDIT_STATE[row.state];
              const errors = row.rejected + row.corrected;
              return (
                <div key={row.slice} className="grid gap-2.5">
                  <div className="flex items-center justify-between gap-3">
                    <span className="text-sm font-medium">{row.slice} audit</span>
                    <Badge tone={state.tone}>
                      <state.icon />
                      {state.label}
                    </Badge>
                  </div>
                  <AuditMeter rate={row.error_rate} threshold={row.threshold} />
                  <p className="text-xs text-muted-foreground">
                    {row.adjudicated === 0 ? (
                      <>No audited questions adjudicated yet · 0 of {row.sample} audited</>
                    ) : (
                      <>
                        <span className="tabular font-medium text-foreground">{formatPercent(row.error_rate)}</span> errors (
                        {errors} of {row.adjudicated} adjudicated; {row.rejected} rejected, {row.corrected} corrected) ·{" "}
                        {row.adjudicated} of {row.sample} audited
                        {row.error_rate_upper_95 != null && <> · 95% upper bound {formatPercent(row.error_rate_upper_95)}</>}
                      </>
                    )}
                  </p>
                </div>
              );
            })}
          </div>
        </ChartCard>
      )}

      <div className={cn("mt-6 grid gap-6", progress.strata ? "xl:grid-cols-[1.4fr_1fr]" : "lg:grid-cols-2")}>
        {progress.strata && (
          <section>
            <h2 className="mb-3 text-[15px] font-semibold">By slice and split</h2>
            <TableContainer>
              <Table>
                <THead>
                  <TR>
                    <TH>Stratum</TH>
                    <TH className="text-right">Questions</TH>
                    <TH className="text-right">Reviewed twice</TH>
                    <TH className="text-right">Approved</TH>
                    <TH className="text-right">Rejected</TH>
                    <TH className="w-40">Adjudicated</TH>
                  </TR>
                </THead>
                <TBody>
                  {progress.strata.map((row) => {
                    const [slice, split] = row.stratum.split(":");
                    const done = row.approved + row.rejected;
                    return (
                      <TR key={row.stratum}>
                        <TD>
                          <span className="font-medium">{slice}</span>
                          <span className="ml-1.5 text-muted-foreground">{split}</span>
                        </TD>
                        <TD className="tabular text-right">{formatNumber(row.items)}</TD>
                        <TD className="tabular text-right">{formatNumber(row.reviewed)}</TD>
                        <TD className="tabular text-right">{formatNumber(row.approved)}</TD>
                        <TD className="tabular text-right">{formatNumber(row.rejected)}</TD>
                        <TD>
                          <Progress
                            value={(done / Math.max(1, row.items)) * 100}
                            tone={done >= row.items ? "green" : "default"}
                            label={`${row.stratum} adjudicated`}
                          />
                        </TD>
                      </TR>
                    );
                  })}
                </TBody>
              </Table>
            </TableContainer>
          </section>
        )}
        {progress.labels && (
          <ChartCard title="Labels given" description="Every check so far, across both reviewers">
            <BarList items={progress.labels.map((row) => ({ label: row.label || "(none)", count: row.count }))} />
          </ChartCard>
        )}

        <section>
          <h2 className="mb-3 text-[15px] font-semibold">Reviewers</h2>
          {progress.reviewers.length === 0 ? (
            <Callout tone="amber" icon={AlertTriangle} title="No reviewers assigned">
              Assign at least {progress.required_reviewers} reviewers on the task page.
            </Callout>
          ) : (
            <TableContainer>
              <Table>
                <THead>
                  <TR>
                    <TH>Reviewer</TH>
                    <TH className="w-40">Done</TH>
                    <TH className="text-right">Last hour</TH>
                    <TH>Last active</TH>
                  </TR>
                </THead>
                <TBody>
                  {progress.reviewers.map((reviewer) => (
                    <TR key={reviewer.id}>
                      <TD className="font-medium">{reviewer.name}</TD>
                      <TD>
                        <div className="grid gap-1">
                          <Progress
                            value={(reviewer.done / Math.max(1, reviewer.target)) * 100}
                            tone={reviewer.done >= reviewer.target ? "green" : "default"}
                            label={`${reviewer.name} progress`}
                          />
                          <span className="tabular text-xs text-muted-foreground">
                            {formatNumber(reviewer.done)} / {formatNumber(reviewer.target)}
                          </span>
                        </div>
                      </TD>
                      <TD className="tabular text-right">{reviewer.last_hour}</TD>
                      <TD className="text-muted-foreground">{timeAgo(reviewer.last_active)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </TableContainer>
          )}
        </section>
      </div>
    </PageContainer>
  );
}
