import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errorMessage } from "@/api/client";
import type { AnnotationTask, DatasetItemReviews, DatasetReviewDecision, DatasetReviewStatus } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Textarea } from "@/components/ui/input";
import { Callout, Skeleton, Stat } from "@/components/ui/misc";
import DatasetReviewForm, { datasetReviewLabels, initialDatasetReview } from "./DatasetReviewForm";
import { ItemView } from "./WorkspacePage";

export default function DatasetReviewPanel({ task, currentUserId }: { task: AnnotationTask; currentUserId?: number }) {
  const [page, setPage] = React.useState(1);
  const [selected, setSelected] = React.useState<number | null>(null);
  const [draft, setDraft] = React.useState(() => initialDatasetReview());
  const [rationale, setRationale] = React.useState("");
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: ["dataset-review-status", task.id, page],
    queryFn: () => api.get<DatasetReviewStatus>(`annotation-tasks/${task.id}/review-status/`, { page, page_size: 20 }),
  });
  const reviews = useQuery({
    queryKey: ["dataset-item-reviews", selected],
    queryFn: () => api.get<DatasetItemReviews>(`annotation-items/${selected}/reviews/`),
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
  const finalize = useMutation({
    mutationFn: () => api.post<DatasetReviewDecision>(`annotation-items/${selected}/review-decision/`, { labels, rationale: rationale.trim() }),
    onSuccess: () => {
      toast.success("Researcher decision recorded. The source record remains unchanged.");
      qc.invalidateQueries({ queryKey: ["dataset-review-status", task.id] });
      qc.invalidateQueries({ queryKey: ["dataset-item-reviews", selected] });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  return <section className="mt-6 grid gap-4" aria-label="Dataset review adjudication">
    <div>
      <h2 className="text-[15px] font-semibold">Dataset-review decisions</h2>
      <p className="mt-1 text-[13px] text-muted-foreground">Collect independent reviews, then adjudicate as a researcher who did not review the item. No labels or approvals are generated automatically.</p>
    </div>
    {status.isError ? <Callout tone="red">{errorMessage(status.error)}</Callout> : status.isLoading ? <Skeleton className="h-36" /> : status.data && <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Awaiting reviews" value={status.data.summary.pending} />
        <Stat label="Ready to adjudicate" value={status.data.summary.ready_for_adjudication} />
        <Stat label="Approved" value={status.data.summary.approved} />
        <Stat label="Rejected" value={status.data.summary.rejected} />
      </div>
      <div className="grid gap-5 xl:grid-cols-[minmax(240px,320px)_1fr]">
        <div className="grid content-start gap-2">
          {status.data.results.map((item) => <button type="button" key={item.id} onClick={() => {
            if (selected !== item.id) {
              setDraft(initialDatasetReview());
              setRationale("");
              setSelected(item.id);
            }
          }} aria-pressed={selected === item.id} className={`rounded-lg border p-3 text-left transition-colors ${selected === item.id ? "border-primary bg-primary/5" : "border-border bg-background hover:bg-hover"}`}>
            <p className="line-clamp-2 text-[13px] font-medium">{item.question}</p>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span>Item {item.position} · {item.review_count} reviews</span>
              <Badge tone={item.decision?.labels.decision === "approve" ? "green" : item.decision ? "red" : "gray"}>
                {item.decision ? item.decision.labels.decision === "approve" ? "Approved" : "Rejected" : "Unresolved"}
              </Badge>
            </div>
          </button>)}
          <div className="mt-2 flex items-center justify-between gap-2">
            <Button variant="secondary" size="sm" disabled={!status.data.previous} onClick={() => setPage((value) => value - 1)}>Previous</Button>
            <span className="text-xs text-muted-foreground">Page {page}</span>
            <Button variant="secondary" size="sm" disabled={!status.data.next} onClick={() => setPage((value) => value + 1)}>Next</Button>
          </div>
        </div>
        <div className="min-w-0 rounded-lg border border-border bg-background p-5 shadow-sm">
          {!selected ? <Callout>Select a record to inspect its source evidence and independent reviews.</Callout> : reviews.isError ? <Callout tone="red">{errorMessage(reviews.error)}</Callout> : !reviews.data ? <Skeleton className="h-72" /> : <div className="grid gap-5">
            <ItemView item={reviews.data.item} task={task} />
            <section className="grid gap-3" aria-label="Independent reviewer labels">
              <h3 className="text-sm font-semibold">Independent reviews</h3>
              {reviews.data.annotations.length === 0 && <p className="text-[13px] text-muted-foreground">No submitted reviews yet.</p>}
              {reviews.data.annotations.map((annotation) => <article key={annotation.id} className="rounded-lg border border-border bg-surface p-3">
                <p className="text-[13px] font-medium">{annotation.annotator_name}</p>
                <dl className="mt-2 grid gap-1 text-xs">
                  {Object.entries(annotation.labels).map(([key, value]) => <div key={key} className="grid grid-cols-[minmax(110px,auto)_1fr] gap-3"><dt className="text-muted-foreground">{key.replaceAll("_", " ")}</dt><dd className="break-words">{String(value)}</dd></div>)}
                </dl>
                {annotation.comment && <p className="mt-2 text-xs text-muted-foreground">{annotation.comment}</p>}
              </article>)}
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
