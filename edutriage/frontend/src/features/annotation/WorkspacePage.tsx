import * as React from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";
import { ArrowLeft, BookOpen, CheckCircle2, CornerDownLeft, PartyPopper, SkipForward } from "lucide-react";
import { errorMessage } from "@/api/client";
import { useAnnotationTask, useNextItem, useSubmitAnnotation } from "@/api/queries";
import type { AnnotationItem, AnnotationTask, LabelOption } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { OutcomeBadge } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/input";
import { SimpleMarkdown } from "@/components/ui/markdown";
import { Callout, EmptyState, Kbd, Progress, Skeleton } from "@/components/ui/misc";
import { useHotkeys } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { BlindBadge, TaskTypeBadge } from "./shared";

const TONE: Record<NonNullable<LabelOption["tone"]>, string> = {
  green: "border-green bg-green-bg text-foreground",
  red: "border-red bg-red-bg text-foreground",
  amber: "border-amber bg-amber-bg text-foreground",
  gray: "border-foreground bg-surface text-foreground",
  blue: "border-blue bg-blue-bg text-foreground",
};

function ItemView({ item, task }: { item: AnnotationItem; task: AnnotationTask }) {
  const p = item.payload;
  return (
    <div className="grid gap-5">
      <div>
        <p className="text-xs font-medium text-muted-foreground">Question</p>
        <p className="mt-1 text-lg font-semibold leading-snug tracking-tight">{p.question}</p>
      </div>
      {p.statement && (
        <div className="rounded-lg border border-blue-border bg-blue-bg/60 p-3.5">
          <p className="text-xs font-medium text-blue">Premise the question assumes</p>
          <p className="mt-1 text-[14px]">{p.statement}</p>
        </div>
      )}
      {p.claim && (
        <div className="rounded-lg border border-border bg-surface p-3.5">
          <p className="text-xs font-medium text-muted-foreground">Claim to check</p>
          <p className="mt-1 text-[14px] font-medium">{p.claim}</p>
        </div>
      )}
      {p.response && (
        <div className="rounded-lg border border-border p-4">
          <div className="mb-2 flex items-center gap-2">
            <span className="text-xs font-medium text-muted-foreground">{p.response.system_label ?? "Response"}</span>
            {p.response.outcome && !task.blind && <OutcomeBadge outcome={p.response.outcome} />}
          </div>
          <p className="text-[15px] font-medium leading-snug">{p.response.short_answer}</p>
          {p.response.explanation.map((s, i) => (
            <p key={i} className="mt-2 text-[14px] leading-7 text-muted-foreground">
              {s}
            </p>
          ))}
        </div>
      )}
      {p.gold_answer && (
        <p className="text-[13px]">
          <span className="text-muted-foreground">Gold answer: </span>
          <span className="font-medium">{p.gold_answer}</span>
        </p>
      )}
      {p.note && <Callout tone="gray">{p.note}</Callout>}
      {p.evidence && p.evidence.length > 0 && (
        <div className="grid gap-2">
          <p className="text-xs font-medium text-muted-foreground">Evidence from the corpus</p>
          {p.evidence.map((e, i) => (
            <div key={i} className="rounded-lg border border-border bg-surface p-3.5">
              <p className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground">
                <BookOpen className="size-3.5" />
                {e.source}
              </p>
              <p className="text-[13px] leading-6">{e.text}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function WorkspacePage() {
  const { taskId } = useParams();
  const id = Number(taskId);
  const { data: task } = useAnnotationTask(id);
  const { data: next, isLoading } = useNextItem(id);
  const submit = useSubmitAnnotation(id);
  const [choice, setChoice] = React.useState<string | null>(null);
  const [ratings, setRatings] = React.useState<Record<string, number>>({});
  const [activeScale, setActiveScale] = React.useState(0);
  const [comment, setComment] = React.useState("");
  const [guidelinesOpen, setGuidelinesOpen] = React.useState(false);
  const startedAt = React.useRef(Date.now());
  usePageMeta([{ label: "My tasks", to: "/annotate" }, { label: task?.title ?? "Task" }]);

  const item = next?.item ?? null;
  React.useEffect(() => {
    setChoice(null);
    setRatings({});
    setActiveScale(0);
    setComment("");
    startedAt.current = Date.now();
  }, [item?.id]);

  const schema = task?.label_schema;
  const scales = schema?.scales ?? [];
  const complete = schema?.kind === "choice" ? !!choice : scales.length > 0 && scales.every((s) => ratings[s.key] != null);

  function save(skipped = false) {
    if (!item || submit.isPending) return;
    if (!skipped && !complete) {
      toast.error(schema?.kind === "choice" ? "Choose a label first." : "Rate every criterion first.");
      return;
    }
    submit.mutate(
      {
        itemId: item.id,
        input: {
          labels: skipped ? {} : schema?.kind === "choice" ? { label: choice! } : ratings,
          comment: comment.trim() || undefined,
          time_spent_ms: Date.now() - startedAt.current,
          skipped,
        },
      },
      { onError: (e) => toast.error(errorMessage(e)) },
    );
  }

  const hotkeys: Record<string, () => void> = {
    Enter: () => save(false),
    s: () => save(true),
    g: () => setGuidelinesOpen(true),
  };
  if (schema?.kind === "choice") {
    for (const o of schema.options ?? []) hotkeys[o.shortcut] = () => setChoice(o.value);
  } else if (scales.length) {
    for (let v = 1; v <= 5; v++) {
      hotkeys[String(v)] = () => {
        const scale = scales[activeScale];
        if (!scale) return;
        setRatings((r) => ({ ...r, [scale.key]: v }));
        setActiveScale((i) => Math.min(scales.length - 1, i + 1));
      };
    }
  }
  useHotkeys(hotkeys, !!item && !guidelinesOpen);

  const pct = next ? (next.done / Math.max(1, next.total)) * 100 : 0;

  return (
    <div className="flex min-h-[calc(100dvh-3.5rem)] flex-col">
      <div className="border-b border-border bg-surface/60">
        <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center gap-3 px-4 py-3 sm:px-6 lg:px-8">
          <Button variant="ghost" size="icon-sm" asChild aria-label="Back to my tasks">
            <Link to="/annotate">
              <ArrowLeft />
            </Link>
          </Button>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="truncate text-[13px] font-semibold">{task?.title ?? "Loading…"}</span>
              {task && <TaskTypeBadge type={task.type} />}
              {task?.blind && <BlindBadge />}
            </div>
            {next && (
              <div className="mt-1.5 flex items-center gap-3">
                <Progress value={pct} className="max-w-xs" label="Task progress" />
                <span className="tabular text-xs text-muted-foreground">
                  {next.done} of {next.total}
                </span>
              </div>
            )}
          </div>
          <Button variant="secondary" size="sm" onClick={() => setGuidelinesOpen(true)}>
            <BookOpen />
            Guidelines
            <Kbd className="ml-1">G</Kbd>
          </Button>
        </div>
      </div>

      <div className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6 lg:px-8">
        {isLoading || !task ? (
          <Skeleton className="h-96 w-full" />
        ) : !item ? (
          <EmptyState
            icon={PartyPopper}
            title="You've finished this task"
            description={`All ${next?.total ?? ""} items are labelled. Thank you.`}
            action={
              <Button asChild>
                <Link to="/annotate">Back to my tasks</Link>
              </Button>
            }
          />
        ) : (
          <div key={item.id} className="grid animate-fade-in gap-6 lg:grid-cols-[1fr_360px]">
            <div className="self-start rounded-lg border border-border bg-background p-6 shadow-sm">
              <p className="mb-4 font-mono text-xs text-faint">Item {item.position}</p>
              <ItemView item={item} task={task} />
            </div>
            <aside className="grid content-start gap-4 lg:sticky lg:top-20 lg:self-start">
              <div className="rounded-lg border border-border bg-background p-4 shadow-sm">
                <p className="mb-3 text-[13px] font-semibold">Your label</p>
                {schema?.kind === "choice" ? (
                  <div className="grid gap-2" role="radiogroup" aria-label="Label">
                    {(schema.options ?? []).map((o) => {
                      const on = choice === o.value;
                      return (
                        <button
                          key={o.value}
                          type="button"
                          role="radio"
                          aria-checked={on}
                          onClick={() => setChoice(o.value)}
                          className={cn(
                            "flex items-start gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors",
                            on ? TONE[o.tone ?? "gray"] : "border-border hover:bg-hover",
                          )}
                        >
                          <Kbd className="mt-0.5">{o.shortcut}</Kbd>
                          <span className="min-w-0">
                            <span className="block text-[13px] font-medium">{o.label}</span>
                            {o.description && <span className="block text-xs text-muted-foreground">{o.description}</span>}
                          </span>
                          {on && <CheckCircle2 className="ml-auto mt-0.5 size-4 shrink-0" />}
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <div className="grid gap-4">
                    {scales.map((s, idx) => (
                      <div key={s.key} className={cn("grid gap-2 rounded-md p-2 transition-colors", idx === activeScale && "bg-surface ring-1 ring-border")} onClick={() => setActiveScale(idx)}>
                        <div className="flex items-center justify-between">
                          <span className="text-[13px] font-medium">{s.label}</span>
                          {idx === activeScale && <span className="text-[11px] text-faint">keys 1–5</span>}
                        </div>
                        <div className="grid grid-cols-5 gap-1.5" role="radiogroup" aria-label={s.label}>
                          {Array.from({ length: s.max - s.min + 1 }, (_, k) => s.min + k).map((v) => (
                            <button
                              key={v}
                              type="button"
                              role="radio"
                              aria-checked={ratings[s.key] === v}
                              onClick={(e) => {
                                e.stopPropagation();
                                setRatings((r) => ({ ...r, [s.key]: v }));
                                setActiveScale(Math.min(scales.length - 1, idx + 1));
                              }}
                              className={cn(
                                "h-8 rounded-md border text-[13px] font-medium transition-colors",
                                ratings[s.key] === v ? "border-foreground bg-foreground text-background" : "border-border hover:bg-hover",
                              )}
                            >
                              {v}
                            </button>
                          ))}
                        </div>
                        <div className="flex justify-between text-[11px] text-faint">
                          <span>{s.low_label}</span>
                          <span>{s.high_label}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                {schema?.allow_comment && (
                  <Textarea
                    className="mt-4"
                    rows={2}
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    placeholder="Comment (optional)"
                    aria-label="Comment"
                  />
                )}
                <div className="mt-4 grid grid-cols-[auto_1fr] gap-2">
                  <Button variant="secondary" onClick={() => save(true)} disabled={submit.isPending}>
                    <SkipForward />
                    Skip
                    <Kbd className="ml-1">S</Kbd>
                  </Button>
                  <Button onClick={() => save(false)} loading={submit.isPending} disabled={!complete}>
                    Save and next
                    <CornerDownLeft />
                  </Button>
                </div>
              </div>
              <p className="px-1 text-xs text-faint">Time is recorded per item to report annotation effort.</p>
            </aside>
          </div>
        )}
      </div>

      <Sheet open={guidelinesOpen} onOpenChange={setGuidelinesOpen}>
        <SheetContent>
          <SheetHeader>
            <SheetTitle className="text-base">Guidelines</SheetTitle>
            <SheetDescription>{task?.title}</SheetDescription>
          </SheetHeader>
          <div className="overflow-y-auto p-5">{task && <SimpleMarkdown source={task.guidelines} />}</div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
