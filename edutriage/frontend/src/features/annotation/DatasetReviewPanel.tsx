import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errorMessage } from "@/api/client";
import type {
  AnnotationTask,
  DatasetItemReviews,
  DatasetReviewDecision,
  DatasetReviewStatus,
  ReviewAgreement,
  ReviewStatusFilter,
} from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/form-controls";
import { Field, Textarea } from "@/components/ui/input";
import { Callout, Skeleton, Stat } from "@/components/ui/misc";
import { formatNumber } from "@/lib/utils";
import DatasetReviewForm, { datasetReviewLabels, draftFromLabels, initialDatasetReview } from "./DatasetReviewForm";
import { AcceptAgreedDialog, REVIEW_FIELDS, ReviewComparison } from "./ReviewComparison";
import { ItemView } from "./WorkspacePage";

type StatusRow = DatasetReviewStatus["results"][number];

const AGREEMENT: Record<ReviewAgreement, { label: string; tone: "green" | "red" | "gray" }> = {
  agree: { label: "Reviewers agree", tone: "green" },
  disagree: { label: "Reviewers disagree", tone: "red" },
  waiting: { label: "Waiting for reviews", tone: "gray" },
};

const EMPTY: Record<ReviewStatusFilter, string> = {
  all: "No questions in this campaign.",
  disagree: "No disagreements are waiting for your decision.",
  agree: "No agreed questions are waiting for your decision.",
  waiting: "Every question has both reviews.",
  decided: "No final decisions yet.",
};

export default function DatasetReviewPanel({ task, currentUserId }: { task: AnnotationTask; currentUserId?: number }) {
  const [filter, setFilter] = React.useState<ReviewStatusFilter>("all");
  const [page, setPage] = React.useState(1);
  const [selected, setSelected] = React.useState<StatusRow | null>(null);
  const [draft, setDraft] = React.useState(() => initialDatasetReview());
  const [rationale, setRationale] = React.useState("");
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: ["dataset-review-status", task.id, filter, page],
    queryFn: () => api.get<DatasetReviewStatus>(`annotation-tasks/${task.id}/review-status/`, { page, page_size: 20, filter }),
  });
  const reviews = useQuery({
    queryKey: ["dataset-item-reviews", selected?.id],
    queryFn: () => api.get<DatasetItemReviews>(`annotation-items/${selected?.id}/reviews/`),
    enabled: selected !== null,
  });
  React.useEffect(() => {
    setDraft(initialDatasetReview(reviews.data?.item.payload));
    setRationale("");
  }, [reviews.data?.item.id]);
  const labels = datasetReviewLabels(draft);
  const ownReview = reviews.data?.annotations.some((annotation) => annotation.annotator === currentUserId);
  const ready = !!reviews.data && reviews.data.annotations.length >= reviews.data.required_reviewers;
  const final = reviews.data?.decision;
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["dataset-review-status", task.id] });
    qc.invalidateQueries({ queryKey: ["dataset-item-reviews"] });
    qc.invalidateQueries({ queryKey: ["annotation-tasks"] });
  };
  const finalize = useMutation({
    mutationFn: () => api.post<DatasetReviewDecision>(`annotation-items/${selected?.id}/review-decision/`, { labels, rationale: rationale.trim() }),
    onSuccess: () => {
      toast.success("Researcher decision recorded. The source record remains unchanged.");
      const rows = status.data?.results ?? [];
      const next = rows[rows.findIndex((row) => row.id === selected?.id) + 1];
      refresh();
      if (next) setSelected(next);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  function choose(row: StatusRow) {
    if (selected?.id === row.id) return;
    setDraft(initialDatasetReview());
    setRationale("");
    setSelected(row);
  }

  function copyLabels(reviewLabels: Record<string, string | number | boolean>, reviewer: string) {
    setDraft(draftFromLabels(reviewLabels, reviews.data?.item.payload));
    toast(`Copied ${reviewer}'s labels. Check them, tick both checks and give your rationale.`);
  }

  const summary = status.data?.summary;
  const filters: { value: ReviewStatusFilter; label: React.ReactNode }[] = summary
    ? [
        { value: "all", label: `All ${formatNumber(summary.total)}` },
        { value: "disagree", label: `Disagree ${formatNumber(summary.disagreed ?? 0)}` },
        { value: "agree", label: `Agree ${formatNumber(summary.agreed ?? 0)}` },
        { value: "waiting", label: `Waiting ${formatNumber(summary.pending)}` },
        { value: "decided", label: `Decided ${formatNumber(summary.approved + summary.rejected)}` },
      ]
    : [];

  return <section className="mt-6 grid gap-4" aria-label="Dataset review adjudication">
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 className="text-[15px] font-semibold">Dataset-review decisions</h2>
        <p className="mt-1 max-w-3xl text-[13px] text-muted-foreground">Import each reviewer's file, accept the questions both reviewers agree on, then decide the disagreements one by one. You decide as a researcher who did not review the question; no label or approval is generated automatically.</p>
      </div>
      {summary && <AcceptAgreedDialog task={task} agreed={summary.agreed ?? 0} onDone={refresh} />}
    </div>
    {status.isError ? <Callout tone="red">{errorMessage(status.error)}</Callout> : status.isLoading ? <Skeleton className="h-36" /> : status.data && summary && <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Stat label="Waiting for reviews" value={formatNumber(summary.pending)} />
        <Stat label="Reviewers agree" value={summary.agreed === undefined ? "—" : formatNumber(summary.agreed)} hint="waiting for your decision" />
        <Stat label="Reviewers disagree" value={summary.disagreed === undefined ? "—" : formatNumber(summary.disagreed)} hint="waiting for your decision" />
        <Stat label="Approved" value={formatNumber(summary.approved)} />
        <Stat label="Rejected" value={formatNumber(summary.rejected)} />
      </div>
      <Segmented value={filter} onChange={(value) => { setFilter(value); setPage(1); }} options={filters} className="max-w-full flex-wrap self-start" />
      <div className="grid gap-5 xl:grid-cols-[minmax(240px,320px)_1fr]">
        <div className="grid content-start gap-2">
          {status.data.results.length === 0 && <p className="rounded-lg border border-dashed border-border p-4 text-[13px] text-muted-foreground">{EMPTY[filter]}</p>}
          {status.data.results.map((item) => {
            const agreement = item.agreement ? AGREEMENT[item.agreement] : null;
            return <button type="button" key={item.id} onClick={() => choose(item)} aria-pressed={selected?.id === item.id} className={`rounded-lg border p-3 text-left transition-colors ${selected?.id === item.id ? "border-primary bg-primary/5" : "border-border bg-background hover:bg-hover"}`}>
              <p className="line-clamp-2 text-[13px] font-medium">{item.question}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <span>Item {item.position} · {item.review_count} reviews</span>
                {item.decision ? <Badge tone={item.decision.labels.decision === "approve" ? "green" : "red"}>
                  {item.decision.labels.decision === "approve" ? "Approved" : "Rejected"}
                </Badge> : agreement ? <Badge tone={agreement.tone}>{agreement.label}</Badge> : <Badge tone="gray">Unresolved</Badge>}
              </div>
              {!item.decision && !!item.differences?.length && <p className="mt-1.5 text-xs text-red">Differ on: {item.differences.map((field) => REVIEW_FIELDS[field] ?? field).join(", ")}</p>}
            </button>;
          })}
          <div className="mt-2 flex items-center justify-between gap-2">
            <Button variant="secondary" size="sm" disabled={!status.data.previous} onClick={() => setPage((value) => value - 1)}>Previous</Button>
            <span className="text-xs text-muted-foreground">Page {page} · {formatNumber(status.data.count)} questions</span>
            <Button variant="secondary" size="sm" disabled={!status.data.next} onClick={() => setPage((value) => value + 1)}>Next</Button>
          </div>
        </div>
        <div className="min-w-0 rounded-lg border border-border bg-background p-5 shadow-sm">
          {!selected ? <Callout>Select a question to compare the two reviews side by side and record your final decision.</Callout> : reviews.isError ? <Callout tone="red">{errorMessage(reviews.error)}</Callout> : !reviews.data ? <Skeleton className="h-72" /> : <div className="grid gap-5">
            <ItemView item={reviews.data.item} task={task} />
            <section className="grid gap-3" aria-label="Independent reviewer labels">
              <h3 className="text-sm font-semibold">Independent reviews</h3>
              {reviews.data.annotations.length === 0
                ? <p className="text-[13px] text-muted-foreground">No submitted reviews yet.</p>
                : <ReviewComparison reviews={reviews.data.annotations} differences={selected.differences ?? []} onUse={copyLabels} disabled={!!final || !ready || ownReview || finalize.isPending} />}
            </section>
            {final ? <Callout tone={final.labels.decision === "approve" ? "green" : "red"} title="Final decision recorded">
              <p>{final.labels.decision === "approve" ? "Approved" : "Rejected"} by {final.adjudicated_by_name ?? `researcher ${final.adjudicated_by}`}.</p>
              <p className="mt-1">{final.rationale}</p>
              <p className="mt-1">This decision is immutable; release creation is a separate explicit step.</p>
            </Callout> : <>
              {!ready && <Callout tone="amber">At least {reviews.data.required_reviewers} independent human reviews are required before a decision can be recorded.</Callout>}
              {ownReview && <Callout tone="amber">You reviewed this record. A different researcher must adjudicate it.</Callout>}
              <DatasetReviewForm value={draft} onChange={setDraft} disabled={!ready || ownReview || finalize.isPending} />
              <Field label="Adjudication rationale" htmlFor="adjudication-rationale" hint="Explain how you resolved the independent reviews. This is retained separately from the reviewed labels.">
                <Textarea id="adjudication-rationale" value={rationale} onChange={(event) => setRationale(event.target.value)} disabled={!ready || ownReview || finalize.isPending} />
              </Field>
              <Button onClick={() => finalize.mutate()} loading={finalize.isPending} disabled={!ready || ownReview || !labels || !rationale.trim()}>Record final researcher decision</Button>
            </>}
          </div>}
        </div>
      </div>
    </>}
  </section>;
}
