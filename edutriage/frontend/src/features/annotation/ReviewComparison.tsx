import * as React from "react";
import { toast } from "sonner";
import { CheckCheck, Copy } from "lucide-react";
import { api, errorMessage } from "@/api/client";
import type { AcceptAgreedResult, AnnotationTask, DatasetItemReviews } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Field, Textarea } from "@/components/ui/input";
import { Callout } from "@/components/ui/misc";
import { Table, TableContainer, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { cn, formatNumber, pluralize } from "@/lib/utils";

type Labels = DatasetItemReviews["annotations"][number]["labels"];

export const REVIEW_FIELDS: Record<string, string> = {
  decision: "Decision",
  slice: "Slice",
  is_answerable: "Answerable",
  has_false_premise: "False premise",
  false_premise_statement: "False-premise statement",
  gold_answer: "Gold answer",
  gold_option: "Gold option",
  scope_max_chapter_id: "Scope chapter ID",
  evidence_verified: "Evidence checked",
  scope_verified: "Scope checked",
  rationale: "Rationale",
};

function shown(value: Labels[string] | undefined): string {
  if (value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (value === "approve") return "Approve";
  if (value === "reject") return "Reject";
  return String(value);
}

/** Each reviewer's labels in a column; rows where they differ are highlighted. */
export function ReviewComparison({
  reviews,
  differences,
  onUse,
  disabled = false,
}: {
  reviews: DatasetItemReviews["annotations"];
  differences: string[];
  onUse: (labels: Labels, reviewer: string) => void;
  disabled?: boolean;
}) {
  const fields = Object.keys(REVIEW_FIELDS).filter((key) => reviews.some((review) => key in review.labels));
  return (
    <div className="grid gap-3">
      <TableContainer>
        <Table aria-label="Reviews side by side">
          <THead>
            <TR>
              <TH className="w-40">Label</TH>
              {reviews.map((review) => (
                <TH key={review.id} className="whitespace-normal">
                  <span className="text-[13px] font-semibold text-foreground">{review.annotator_name}</span>
                </TH>
              ))}
            </TR>
          </THead>
          <TBody>
            {fields.map((key) => {
              const differs = differences.includes(key);
              return (
                <TR key={key} className={cn(differs && "bg-amber-bg")}>
                  <TD className="align-top text-xs text-muted-foreground">
                    {REVIEW_FIELDS[key]}
                    {differs && (
                      <Badge tone="amber" className="ml-2">
                        differs
                      </Badge>
                    )}
                  </TD>
                  {reviews.map((review) => {
                    const value = review.labels[key];
                    return (
                      <TD
                        key={review.id}
                        className={cn(
                          "break-words align-top text-[13px]",
                          key === "decision" && "font-semibold",
                          value === "approve" && "text-green",
                          value === "reject" && "text-red",
                        )}
                      >
                        {shown(value)}
                      </TD>
                    );
                  })}
                </TR>
              );
            })}
            {reviews.some((review) => review.comment) && (
              <TR>
                <TD className="align-top text-xs text-muted-foreground">Comment</TD>
                {reviews.map((review) => (
                  <TD key={review.id} className="break-words align-top text-[13px]">
                    {review.comment || "—"}
                  </TD>
                ))}
              </TR>
            )}
          </TBody>
        </Table>
      </TableContainer>
      <div className="flex flex-wrap gap-2">
        {reviews.map((review) => (
          <Button key={review.id} size="sm" variant="secondary" disabled={disabled} onClick={() => onUse(review.labels, review.annotator_name)}>
            <Copy />
            Use {review.annotator_name}'s labels
          </Button>
        ))}
      </div>
    </div>
  );
}

const AGREED_RATIONALE = "Both independent reviewers gave the same decision and labels.";

/** Final decisions, in batches, for every question both reviewers agree on. */
export function AcceptAgreedDialog({ task, agreed, onDone }: { task: AnnotationTask; agreed: number; onDone: () => void }) {
  const [rationale, setRationale] = React.useState(AGREED_RATIONALE);
  const [running, setRunning] = React.useState(false);
  const [progress, setProgress] = React.useState<{ accepted: number; failed: AcceptAgreedResult["failed"] } | null>(null);

  async function run() {
    setRunning(true);
    let accepted = 0;
    try {
      for (;;) {
        const result = await api.post<AcceptAgreedResult>(`annotation-tasks/${task.id}/accept-agreed/`, {
          rationale: rationale.trim(),
          limit: 50,
        });
        accepted += result.accepted;
        // A question that failed stays agreed and is tried again with each batch: keep the latest list.
        setProgress({ accepted, failed: result.failed });
        if (result.accepted === 0 || result.remaining === 0) break;
      }
      toast.success(`${pluralize(accepted, "agreed question")} now ${accepted === 1 ? "has" : "have"} a final decision.`);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setRunning(false);
      onDone();
    }
  }

  return (
    <Dialog onOpenChange={(open) => !open && !running && setProgress(null)}>
      <DialogTrigger asChild>
        <Button disabled={agreed === 0}>
          <CheckCheck />
          Accept agreed ({formatNumber(agreed)})
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Accept the questions both reviewers agree on</DialogTitle>
          <DialogDescription>
            {pluralize(agreed, "question")} {agreed === 1 ? "has" : "have"} both reviews with the same decision and the same labels (each reviewer's own
            rationale text is not compared). Each gets a final decision with those labels and your rationale below. Disagreements
            are left for you to decide one by one.
          </DialogDescription>
        </DialogHeader>
        <DialogBody>
          <Callout tone="amber">Final decisions cannot be changed. Look through the “Agree” list first if you want to check any of them.</Callout>
          <Field label="Your rationale, recorded with every accepted decision" htmlFor="agreed-rationale">
            <Textarea id="agreed-rationale" rows={2} value={rationale} onChange={(event) => setRationale(event.target.value)} disabled={running} />
          </Field>
          {progress && (
            <Callout tone={progress.failed.length ? "amber" : "green"} title={`${formatNumber(progress.accepted)} accepted${running ? " so far…" : ""}`}>
              {progress.failed.length > 0 && (
                <ul className="mt-1 list-disc space-y-1 pl-4">
                  {progress.failed.slice(0, 5).map((row) => (
                    <li key={row.item_id}>
                      Item {row.item_id}: {row.error}
                    </li>
                  ))}
                  {progress.failed.length > 5 && <li>… and {progress.failed.length - 5} more, left for you to decide</li>}
                </ul>
              )}
            </Callout>
          )}
        </DialogBody>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="secondary" disabled={running}>
              Close
            </Button>
          </DialogClose>
          <Button onClick={run} loading={running} disabled={!rationale.trim() || agreed === 0}>
            Accept {pluralize(agreed, "question")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
