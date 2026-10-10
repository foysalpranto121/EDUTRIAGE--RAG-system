import * as React from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import {
  AlertTriangle,
  Ban,
  BookOpen,
  Check,
  Copy,
  Flag,
  GraduationCap,
  RotateCcw,
  Send,
  ThumbsDown,
  ThumbsUp,
  Workflow,
} from "lucide-react";
import { errorMessage } from "@/api/client";
import { useFeedback, useSendToTeacher } from "@/api/queries";
import type { Citation, PipelineResponse, PipelineRun } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, Textarea } from "@/components/ui/input";
import { Tooltip } from "@/components/ui/menu";
import { cn, formatMs } from "@/lib/utils";
import { CitationChip, useOpenEvidence } from "./evidence";
import { FAILURE_LABEL, OutcomeBadge } from "./status";

function useCitationIndex(response: PipelineResponse) {
  return React.useMemo(() => {
    const order: Citation[] = [];
    const seen = new Map<number, number>();
    const add = (c: Citation) => {
      if (!seen.has(c.chunk_id)) {
        seen.set(c.chunk_id, order.length + 1);
        order.push(c);
      }
    };
    if (response.premise?.citation) add(response.premise.citation);
    response.explanation.forEach((s) => s.citations.forEach(add));
    return { order, indexOf: (id: number) => seen.get(id) ?? 0 };
  }, [response]);
}

function SendToTeacherDialog({
  open,
  onOpenChange,
  response,
  runId,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  response: PipelineResponse;
  runId: string;
}) {
  const [note, setNote] = React.useState("");
  const send = useSendToTeacher();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Send this question to your teacher</DialogTitle>
          <DialogDescription>Your teacher will see the question and can answer it in the app.</DialogDescription>
        </DialogHeader>
        <DialogBody>
          <Field label="Add a note (optional)" htmlFor="teacher-note" hint="For example, where you heard about this topic.">
            <Textarea id="teacher-note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} rows={3} />
          </Field>
        </DialogBody>
        <DialogFooter>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            loading={send.isPending}
            onClick={() =>
              send.mutate(
                { responseId: response.id, runId, note },
                {
                  onSuccess: () => {
                    toast.success("Sent to your teacher");
                    onOpenChange(false);
                  },
                  onError: (e) => toast.error(errorMessage(e)),
                },
              )
            }
          >
            <Send />
            Send
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function FlagDialog({
  open,
  onOpenChange,
  response,
  runId,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  response: PipelineResponse;
  runId: string;
}) {
  const reasons = ["The answer is wrong", "The answer is confusing", "It doesn't answer my question", "Other"];
  const [reason, setReason] = React.useState(reasons[0]);
  const [detail, setDetail] = React.useState("");
  const fb = useFeedback();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Report a problem with this answer</DialogTitle>
          <DialogDescription>Your teacher will review it. Reports also help us improve the tutor.</DialogDescription>
        </DialogHeader>
        <DialogBody>
          <div className="grid gap-2" role="radiogroup" aria-label="Reason">
            {reasons.map((r) => (
              <button
                key={r}
                type="button"
                role="radio"
                aria-checked={reason === r}
                onClick={() => setReason(r)}
                className={cn(
                  "flex items-center gap-3 rounded-md border px-3 py-2.5 text-left text-[13px] transition-colors",
                  reason === r ? "border-foreground bg-surface" : "border-border hover:bg-hover",
                )}
              >
                <span className={cn("flex size-4 items-center justify-center rounded-full border", reason === r ? "border-foreground" : "border-border-strong")}>
                  {reason === r && <span className="size-2 rounded-full bg-foreground" />}
                </span>
                {r}
              </button>
            ))}
          </div>
          <Field label="Details (optional)" htmlFor="flag-detail">
            <Textarea id="flag-detail" value={detail} onChange={(e) => setDetail(e.target.value)} rows={3} maxLength={300} />
          </Field>
        </DialogBody>
        <DialogFooter>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            loading={fb.isPending}
            onClick={() =>
              fb.mutate(
                { responseId: response.id, runId, flag_reason: detail.trim() ? `${reason}: ${detail.trim()}` : reason },
                {
                  onSuccess: () => {
                    toast.success("Thanks. Your teacher will take a look.");
                    onOpenChange(false);
                  },
                  onError: (e) => toast.error(errorMessage(e)),
                },
              )
            }
          >
            Send report
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function FeedbackBar({ run, response, showTrace }: { run: PipelineRun; response: PipelineResponse; showTrace?: boolean }) {
  const fb = useFeedback();
  const [flagOpen, setFlagOpen] = React.useState(false);
  const helpful = response.feedback.helpful;

  function copy() {
    const text = [response.short_answer, ...response.explanation.map((s) => s.text)].filter(Boolean).join("\n");
    navigator.clipboard
      .writeText(text)
      .then(() => toast.success("Answer copied"))
      .catch(() => toast.error("Copy failed. Select the text instead."));
  }

  return (
    <div className="flex flex-wrap items-center gap-1 border-t border-border px-4 py-2">
      <Tooltip content="Helpful">
        <Button
          variant="ghost"
          size="icon-xs"
          aria-pressed={helpful === true}
          aria-label="Mark as helpful"
          className={cn(helpful === true && "bg-green-bg text-green hover:bg-green-bg")}
          onClick={() => fb.mutate({ responseId: response.id, runId: run.id, helpful: true })}
        >
          <ThumbsUp />
        </Button>
      </Tooltip>
      <Tooltip content="Not helpful">
        <Button
          variant="ghost"
          size="icon-xs"
          aria-pressed={helpful === false}
          aria-label="Mark as not helpful"
          className={cn(helpful === false && "bg-red-bg text-red hover:bg-red-bg")}
          onClick={() => fb.mutate({ responseId: response.id, runId: run.id, helpful: false })}
        >
          <ThumbsDown />
        </Button>
      </Tooltip>
      {response.outcome !== "deferred" && (
        <Tooltip content="Copy answer">
          <Button variant="ghost" size="icon-xs" aria-label="Copy answer" onClick={copy}>
            <Copy />
          </Button>
        </Tooltip>
      )}
      <Tooltip content={response.feedback.flagged ? "Reported" : "Report a problem"}>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label="Report a problem"
          disabled={response.feedback.flagged}
          className={cn(response.feedback.flagged && "text-red")}
          onClick={() => setFlagOpen(true)}
        >
          <Flag />
        </Button>
      </Tooltip>
      <span className="flex-1" />
      <span className="tabular text-xs text-faint">{formatMs(run.elapsed_ms)}</span>
      {showTrace && (
        <Button variant="muted" size="xs" asChild>
          <Link to={`/research/inspector/${run.id}`}>
            <Workflow />
            Trace
          </Link>
        </Button>
      )}
      <FlagDialog open={flagOpen} onOpenChange={setFlagOpen} response={response} runId={run.id} />
    </div>
  );
}

export function AnswerCard({
  run,
  showTrace,
  compact,
  onRetry,
  header,
  feedback = true,
}: {
  run: PipelineRun;
  showTrace?: boolean;
  compact?: boolean;
  onRetry?: () => void;
  header?: React.ReactNode;
  feedback?: boolean;
}) {
  const openEvidence = useOpenEvidence();
  const [sendOpen, setSendOpen] = React.useState(false);

  if (run.status === "failed") {
    return (
      <div className="rounded-lg border border-red-border bg-red-bg/50 p-4">
        {header}
        <div className="flex gap-3">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-red" />
          <div className="min-w-0 flex-1">
            <p className="text-[13px] font-medium">The tutor couldn't answer this question</p>
            <p className="mt-0.5 text-[13px] text-muted-foreground">{run.error?.message ?? "Unknown error."}</p>
          </div>
          {onRetry && (
            <Button variant="secondary" size="sm" onClick={onRetry}>
              <RotateCcw />
              Try again
            </Button>
          )}
        </div>
      </div>
    );
  }

  if (run.status === "cancelled") {
    return (
      <div className="flex items-center gap-2 rounded-lg border border-dashed border-border-strong px-4 py-3 text-[13px] text-muted-foreground">
        {header}
        <Ban className="size-4" />
        You cancelled this question.
        {onRetry && (
          <Button variant="link" size="sm" className="ml-auto" onClick={onRetry}>
            Ask again
          </Button>
        )}
      </div>
    );
  }

  const response = run.response;
  if (!response) return null;
  return (
    <AnswerBody
      run={run}
      response={response}
      openEvidence={openEvidence}
      compact={compact}
      showTrace={showTrace}
      header={header}
      feedback={feedback}
      onSend={() => setSendOpen(true)}
      sendDialog={<SendToTeacherDialog open={sendOpen} onOpenChange={setSendOpen} response={response} runId={run.id} />}
    />
  );
}

function AnswerBody({
  run,
  response,
  openEvidence,
  compact,
  showTrace,
  header,
  feedback,
  onSend,
  sendDialog,
}: {
  run: PipelineRun;
  response: PipelineResponse;
  openEvidence: ReturnType<typeof useOpenEvidence>;
  compact?: boolean;
  showTrace?: boolean;
  header?: React.ReactNode;
  feedback?: boolean;
  onSend: () => void;
  sendDialog: React.ReactNode;
}) {
  const { order, indexOf } = useCitationIndex(response);
  const chip = (c: Citation, sentence?: string) => (
    <CitationChip
      key={c.chunk_id}
      index={indexOf(c.chunk_id)}
      title={c.label}
      onClick={() => openEvidence({ kind: "chunk", chunkId: c.chunk_id, sentence, support: c.support_score, index: indexOf(c.chunk_id) })}
    />
  );

  return (
    <article className="animate-fade-in overflow-hidden rounded-lg border border-border bg-background shadow-sm">
      <div className={cn("grid gap-4", compact ? "p-4" : "p-5")}>
        <div className="flex flex-wrap items-center gap-2">
          {header}
          {response.outcome === "answered" && response.gate_threshold === 0 ? (
            <Badge tone="gray" size="md" title="This system has no verification step">
              Answered · not verified
            </Badge>
          ) : (
            <OutcomeBadge outcome={response.outcome} long size="md" />
          )}
          {response.failure_type && response.outcome === "answered" && showTrace && (
            <Badge tone="gray" size="md">
              Fixed: {FAILURE_LABEL[response.failure_type].toLowerCase()}
            </Badge>
          )}
        </div>

        {response.outcome === "premise_corrected" && response.premise && (
          <div className="grid gap-2 rounded-md border border-blue-border bg-blue-bg/60 p-3.5 text-[13px]">
            <p>
              <span className="text-muted-foreground">Your question assumes </span>
              <span className="font-medium line-through decoration-blue/50">“{response.premise.statement.replace(/\.$/, "")}”</span>
            </p>
            <p className="leading-relaxed">
              <span className="font-medium text-blue">Your textbook says: </span>
              {response.premise.correction}
              {response.premise.citation && chip(response.premise.citation, response.premise.correction)}
            </p>
          </div>
        )}

        {response.outcome === "deferred" && response.deferral ? (
          <div className="grid gap-3">
            <div className="flex gap-3">
              <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-amber-bg text-amber">
                <GraduationCap className="size-[18px]" />
              </div>
              <div className="min-w-0">
                <p className="text-[15px] font-medium leading-snug">{response.deferral.message}</p>
                <p className="mt-1 text-[13px] text-muted-foreground">
                  To avoid giving you an answer that isn't in your course, the tutor suggests asking your teacher.
                </p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2 pl-12">
              {response.deferral.nearest_lesson && (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => openEvidence({ kind: "lesson", lessonId: response.deferral!.nearest_lesson!.id })}
                >
                  <BookOpen />
                  Open “{response.deferral.nearest_lesson.title}”
                </Button>
              )}
              {response.review ? (
                <Badge tone={response.review.status === "answered" ? "green" : "gray"} size="md">
                  <Check />
                  {response.review.status === "answered" ? "Your teacher answered" : "Sent to your teacher"}
                </Badge>
              ) : feedback ? (
                <Button size="sm" onClick={onSend}>
                  <Send />
                  Send to my teacher
                </Button>
              ) : null}
            </div>
            {response.review?.teacher_answer && (
              <div className="ml-12 rounded-md border border-border bg-surface p-3.5">
                <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                  <GraduationCap className="size-3.5" />
                  Teacher's answer
                </p>
                <p className="text-[14px] leading-relaxed">{response.review.teacher_answer}</p>
              </div>
            )}
          </div>
        ) : (
          <>
            {response.short_answer && (
              <p className={cn("font-medium leading-snug tracking-tight", compact ? "text-[15px]" : "text-[17px]")}>
                {response.short_answer}
              </p>
            )}
            {response.explanation.length > 0 && (
              <div className="grid gap-2 text-[14px] leading-7 text-foreground/90">
                {response.explanation.map((s, i) => (
                  <p key={i}>
                    {s.text}
                    {s.citations.map((c) => chip(c, s.text))}
                  </p>
                ))}
              </div>
            )}
            {response.explanation.length === 0 && run.system_key !== "edutriage" && (
              <p className="text-xs text-faint">No citations: this system did not ground its answer in the textbook.</p>
            )}
          </>
        )}

        {order.length > 0 && !compact && (
          <div className="grid gap-1.5 border-t border-border pt-3">
            <p className="text-xs font-medium text-muted-foreground">Sources</p>
            <ul className="grid gap-1">
              {order.map((c, i) => (
                <li key={c.chunk_id}>
                  <button
                    type="button"
                    onClick={() => openEvidence({ kind: "chunk", chunkId: c.chunk_id, support: c.support_score, index: i + 1 })}
                    className="group flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-[13px] transition-colors hover:bg-hover"
                  >
                    <span className="flex size-[18px] items-center justify-center rounded border border-border bg-surface font-mono text-[10.5px] text-muted-foreground">
                      {i + 1}
                    </span>
                    <span className="truncate text-muted-foreground group-hover:text-foreground">{c.label}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {feedback && <FeedbackBar run={run} response={response} showTrace={showTrace} />}
      {!feedback && showTrace && (
        <div className="flex items-center justify-between border-t border-border px-4 py-2 text-xs text-faint">
          <span className="tabular">
            {formatMs(run.elapsed_ms)} · {run.cost?.llm_calls ?? 0} LLM calls
          </span>
          <Button variant="muted" size="xs" asChild>
            <Link to={`/research/inspector/${run.id}`}>
              <Workflow />
              Trace
            </Link>
          </Button>
        </div>
      )}
      {sendDialog}
    </article>
  );
}
