import * as React from "react";
import { BookOpen, ChevronRight } from "lucide-react";
import { useChunk, useLesson } from "@/api/queries";
import type { Breadcrumb } from "@/api/types";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/dialog";
import { Callout, Progress, Skeleton } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

export type EvidenceTarget =
  | { kind: "chunk"; chunkId: number; sentence?: string; support?: number; index?: number }
  | { kind: "lesson"; lessonId: number };

const EvidenceContext = React.createContext<(t: EvidenceTarget) => void>(() => {});

export function useOpenEvidence() {
  return React.useContext(EvidenceContext);
}

function words(s: string) {
  return new Set(s.toLowerCase().replace(/[^a-z0-9 ]/g, " ").split(/\s+/).filter((w) => w.length > 3));
}

/** Highlights the sentence in the passage that best matches the cited claim. */
function HighlightedPassage({ text, sentence }: { text: string; sentence?: string }) {
  const parts = text.match(/[^.!?]+[.!?]+\s*/g) ?? [text];
  let best = -1;
  if (sentence) {
    const target = words(sentence);
    let bestScore = 0;
    parts.forEach((p, i) => {
      const w = words(p);
      let score = 0;
      for (const t of target) if (w.has(t)) score++;
      if (score > bestScore) {
        bestScore = score;
        best = i;
      }
    });
  }
  return (
    <p className="text-[15px] leading-7 text-foreground">
      {parts.map((p, i) => (
        <span
          key={i}
          className={cn(i === best && "rounded-sm bg-amber-bg px-0.5 shadow-[inset_0_-2px_0_var(--amber-border)]")}
        >
          {p}
        </span>
      ))}
    </p>
  );
}

function Crumbs({ b }: { b: Breadcrumb }) {
  return (
    <p className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
      <span>{b.textbook}</span>
      <ChevronRight className="size-3" />
      <span>
        Chapter {b.chapter_number} · {b.chapter}
      </span>
      <ChevronRight className="size-3" />
      <span className="font-medium text-foreground">{b.lesson}</span>
    </p>
  );
}

function ChunkView({ target }: { target: Extract<EvidenceTarget, { kind: "chunk" }> }) {
  const { data, isLoading, isError } = useChunk(target.chunkId);
  if (isLoading) return <Skeleton className="h-32 w-full" />;
  if (isError || !data) return <Callout tone="red" title="Could not load this passage." />;
  return (
    <div className="grid gap-5">
      <Crumbs b={data.breadcrumb} />
      <div className="rounded-lg border border-border bg-surface p-4">
        <HighlightedPassage text={data.text} sentence={target.sentence} />
      </div>
      {target.support != null && (
        <div className="grid gap-2">
          <div className="flex items-center justify-between text-[13px]">
            <span className="text-muted-foreground">Support score from the verifier</span>
            <span className="tabular font-medium">{target.support.toFixed(2)}</span>
          </div>
          <Progress value={target.support * 100} tone={target.support >= 0.7 ? "green" : "amber"} label="Support score" />
          <p className="text-xs text-muted-foreground">
            How strongly this passage supports the sentence it is cited for (0 = no support, 1 = fully supported).
          </p>
        </div>
      )}
      <p className="text-xs text-faint">
        Passage {data.order} of lesson “{data.breadcrumb.lesson}” · {data.word_count} words
      </p>
    </div>
  );
}

function LessonView({ lessonId }: { lessonId: number }) {
  const { data, isLoading, isError } = useLesson(lessonId);
  if (isLoading) return <Skeleton className="h-48 w-full" />;
  if (isError || !data) return <Callout tone="red" title="Could not load this lesson." />;
  return (
    <div className="grid gap-4">
      <Crumbs b={data.breadcrumb} />
      {data.chunks.map((c) => (
        <p key={c.id} className="text-[15px] leading-7">
          {c.text}
        </p>
      ))}
    </div>
  );
}

export function EvidenceProvider({ children }: { children: React.ReactNode }) {
  const [target, setTarget] = React.useState<EvidenceTarget | null>(null);
  const [open, setOpen] = React.useState(false);
  const openEvidence = React.useCallback((t: EvidenceTarget) => {
    setTarget(t);
    setOpen(true);
  }, []);
  return (
    <EvidenceContext.Provider value={openEvidence}>
      {children}
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent className="max-w-lg">
          <SheetHeader>
            <SheetTitle className="flex items-center gap-2 text-base">
              <BookOpen className="size-4 text-muted-foreground" />
              {target?.kind === "lesson" ? "Textbook lesson" : `Source${target?.index ? ` ${target.index}` : ""}`}
            </SheetTitle>
            <SheetDescription>
              {target?.kind === "lesson"
                ? "The closest section of your textbook."
                : "The textbook passage this sentence is based on. The matching sentence is highlighted."}
            </SheetDescription>
          </SheetHeader>
          <div className="scrollbar-thin flex-1 overflow-y-auto p-5">
            {target?.kind === "chunk" && <ChunkView target={target} />}
            {target?.kind === "lesson" && <LessonView lessonId={target.lessonId} />}
          </div>
        </SheetContent>
      </Sheet>
    </EvidenceContext.Provider>
  );
}

export function CitationChip({
  index,
  onClick,
  title,
}: {
  index: number;
  onClick: () => void;
  title?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      aria-label={`Open source ${index}${title ? `: ${title}` : ""}`}
      className="mx-0.5 inline-flex h-[18px] min-w-[18px] -translate-y-px items-center justify-center rounded border border-border bg-surface px-1 align-middle font-mono text-[10.5px] font-medium text-muted-foreground transition-colors hover:border-blue-border hover:bg-blue-bg hover:text-blue"
    >
      {index}
    </button>
  );
}
