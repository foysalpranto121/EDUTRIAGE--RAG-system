import * as React from "react";
import { toast } from "sonner";
import { ArrowLeft, Check, Flag, GraduationCap, Inbox, MessageSquareQuote, Send, X } from "lucide-react";
import { errorMessage } from "@/api/client";
import { useResolveReview, useReviews } from "@/api/queries";
import type { ReviewStatus, TeacherReview } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { OutcomeBadge } from "@/components/domain/status";
import { useOpenEvidence } from "@/components/domain/evidence";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/form-controls";
import { Field, Textarea } from "@/components/ui/input";
import { EmptyState, PageHeader, Skeleton } from "@/components/ui/misc";
import { cn, formatDateTime, timeAgo } from "@/lib/utils";

function ReasonBadge({ r }: { r: TeacherReview }) {
  return r.reason === "flagged" ? (
    <Badge tone="red">
      <Flag />
      Reported
    </Badge>
  ) : (
    <Badge tone="amber">
      <GraduationCap />
      Deferred
    </Badge>
  );
}

function TutorResponse({ r }: { r: TeacherReview }) {
  const openEvidence = useOpenEvidence();
  const res = r.response;
  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <div className="mb-3 flex items-center gap-2">
        <span className="text-xs font-medium text-muted-foreground">What the tutor said</span>
        <OutcomeBadge outcome={res.outcome} />
      </div>
      {res.outcome === "deferred" ? (
        <div className="grid gap-2 text-[13px]">
          <p>{res.deferral?.message}</p>
          {res.deferral?.nearest_lesson && (
            <Button variant="link" size="sm" className="justify-start" onClick={() => openEvidence({ kind: "lesson", lessonId: res.deferral!.nearest_lesson!.id })}>
              Open nearest lesson: {res.deferral.nearest_lesson.title}
            </Button>
          )}
        </div>
      ) : (
        <div className="grid gap-2 text-[13px] leading-relaxed">
          {res.premise && (
            <p className="text-muted-foreground">
              Corrected premise: <span className="text-foreground">{res.premise.correction}</span>
            </p>
          )}
          <p className="font-medium">{res.short_answer}</p>
          {res.explanation.map((s, i) => (
            <p key={i} className="text-muted-foreground">
              {s.text}
            </p>
          ))}
        </div>
      )}
    </div>
  );
}

function Detail({ r, onBack }: { r: TeacherReview; onBack: () => void }) {
  const [answer, setAnswer] = React.useState("");
  const [error, setError] = React.useState<string>();
  const resolve = useResolveReview();
  React.useEffect(() => {
    setAnswer("");
    setError(undefined);
  }, [r.id]);

  function act(status: "answered" | "dismissed") {
    if (status === "answered" && !answer.trim()) {
      setError("Write an answer before sending.");
      return;
    }
    resolve.mutate(
      { id: r.id, status, teacher_answer: status === "answered" ? answer : undefined },
      {
        onSuccess: () => {
          toast.success(status === "answered" ? "Answer sent to the student" : "Review dismissed");
          onBack();
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  }

  return (
    <div className="grid gap-5">
      <Button variant="ghost" size="sm" className="w-fit md:hidden" onClick={onBack}>
        <ArrowLeft />
        Back to queue
      </Button>
      <div>
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <ReasonBadge r={r} />
          <span className="text-xs text-muted-foreground">
            {r.student_name}
            {r.student_grade ? ` · Grade ${r.student_grade}` : ""} · {r.textbook_title} · {formatDateTime(r.created_at)}
          </span>
        </div>
        <h2 className="text-xl font-semibold tracking-tight">{r.question_text}</h2>
      </div>
      {r.student_note && (
        <div className="flex gap-3 rounded-lg border border-border p-3.5 text-[13px]">
          <MessageSquareQuote className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
          <div>
            <p className="text-xs font-medium text-muted-foreground">Note from the student</p>
            <p className="mt-0.5">{r.student_note}</p>
          </div>
        </div>
      )}
      <TutorResponse r={r} />
      {r.status === "open" ? (
        <div className="grid gap-3">
          <Field label="Your answer" htmlFor="teacher-answer" error={error} hint="The student sees this under the tutor's response.">
            <Textarea
              id="teacher-answer"
              rows={5}
              value={answer}
              onChange={(e) => {
                setAnswer(e.target.value);
                setError(undefined);
              }}
              placeholder="Explain at the student's level, and point to a lesson if one helps."
              aria-invalid={!!error}
            />
          </Field>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={() => act("dismissed")} loading={resolve.isPending && resolve.variables?.status === "dismissed"}>
              <X />
              Dismiss
            </Button>
            <Button onClick={() => act("answered")} loading={resolve.isPending && resolve.variables?.status === "answered"}>
              <Send />
              Send answer
            </Button>
          </div>
        </div>
      ) : r.status === "answered" ? (
        <div className="rounded-lg border border-green-border bg-green-bg/50 p-4">
          <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-green">
            <Check className="size-3.5" />
            You answered {timeAgo(r.resolved_at)}
          </p>
          <p className="text-[14px] leading-relaxed">{r.teacher_answer}</p>
        </div>
      ) : (
        <p className="text-[13px] text-muted-foreground">Dismissed {timeAgo(r.resolved_at)}.</p>
      )}
    </div>
  );
}

export default function ReviewsPage() {
  usePageMeta([{ label: "Reviews" }]);
  const [status, setStatus] = React.useState<ReviewStatus>("open");
  const { data, isLoading } = useReviews(status);
  const { data: open } = useReviews("open");
  const [selectedId, setSelectedId] = React.useState<number | null>(null);
  const [mobileDetail, setMobileDetail] = React.useState(false);
  const selected = data?.find((r) => r.id === selectedId) ?? data?.[0] ?? null;

  React.useEffect(() => {
    setSelectedId(null);
    setMobileDetail(false);
  }, [status]);

  return (
    <PageContainer wide>
      <PageHeader
        title="Review queue"
        description="Questions the tutor deferred to you because they're outside the textbook, and answers students reported."
      />
      <div className="mt-6">
        <Segmented<ReviewStatus>
          value={status}
          onChange={setStatus}
          options={[
            { value: "open", label: <>Open {open ? <span className="tabular rounded bg-subtle px-1 text-[11px]">{open.length}</span> : null}</> },
            { value: "answered", label: "Answered" },
            { value: "dismissed", label: "Dismissed" },
          ]}
        />
      </div>
      <div className="mt-4">
        {isLoading ? (
          <Skeleton className="h-96 w-full" />
        ) : !data?.length ? (
          <EmptyState
            icon={Inbox}
            title={status === "open" ? "You're all caught up" : `No ${status} reviews`}
            description={status === "open" ? "New deferred or reported questions will appear here." : undefined}
          />
        ) : (
          <div className="grid overflow-hidden rounded-lg border border-border bg-background shadow-sm md:grid-cols-[340px_1fr]">
            <ul className={cn("divide-y divide-border border-border md:max-h-[70dvh] md:overflow-y-auto md:border-r", mobileDetail && "hidden md:block")}>
              {data.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedId(r.id);
                      setMobileDetail(true);
                    }}
                    aria-current={selected?.id === r.id ? "true" : undefined}
                    className={cn("grid w-full gap-1.5 px-4 py-3 text-left transition-colors hover:bg-surface", selected?.id === r.id && "bg-surface shadow-[inset_2px_0_0_var(--foreground)]")}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs text-muted-foreground">
                        {r.student_name}
                        {r.student_grade ? ` · Grade ${r.student_grade}` : ""}
                      </span>
                      <span className="shrink-0 text-xs text-faint">{timeAgo(r.created_at)}</span>
                    </div>
                    <p className="line-clamp-2 text-[13px] font-medium leading-snug">{r.question_text}</p>
                    <div className="flex items-center gap-2">
                      <ReasonBadge r={r} />
                      <span className="truncate text-xs text-faint">{r.textbook_title}</span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
            <div className={cn("p-5 sm:p-6", !mobileDetail && "hidden md:block")}>{selected && <Detail r={selected} onBack={() => setMobileDetail(false)} />}</div>
          </div>
        )}
      </div>
    </PageContainer>
  );
}
