import * as React from "react";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { ArrowUpRight, BookOpenCheck, MessagesSquare, Sparkles } from "lucide-react";
import { errorMessage } from "@/api/client";
import { useConversations, useStartConversation, useSuggestedQuestions } from "@/api/queries";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { ScopeSelector, type Scope } from "@/components/domain/scope-selector";
import { OutcomeBadge } from "@/components/domain/status";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/misc";
import { isMockMode, timeAgo } from "@/lib/utils";
import { Composer } from "./Composer";

const TAG_LABEL: Record<string, { label: string; tone: "gray" | "blue" | "amber" | "purple" | "green" }> = {
  answered: { label: "Direct", tone: "green" },
  repair: { label: "Needs a fix", tone: "gray" },
  misconception: { label: "Misconception", tone: "blue" },
  scope: { label: "Beyond your level", tone: "purple" },
  out_of_syllabus: { label: "Not in textbook", tone: "amber" },
};

export default function AskPage() {
  usePageMeta([{ label: "Ask" }]);
  const navigate = useNavigate();
  const [scope, setScope] = React.useState<Scope>({ textbookId: undefined, maxChapter: undefined });
  const [draft, setDraft] = React.useState("");
  const start = useStartConversation();
  const { data: suggestions } = useSuggestedQuestions(scope.textbookId);
  const { data: conversations, isLoading } = useConversations();
  const onScope = React.useCallback((s: Scope) => setScope(s), []);

  function ask(text: string) {
    if (!scope.textbookId || !scope.maxChapter) {
      toast.error("Choose your textbook and chapter first.");
      return;
    }
    start.mutate(
      { textbook_id: scope.textbookId, scope_max_chapter: scope.maxChapter, question: text },
      {
        onSuccess: (c) => navigate(`/ask/${c.id}`),
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  }

  return (
    <PageContainer className="max-w-4xl pb-12">
      <div className="pt-2 sm:pt-8">
        <div className="mb-6 flex items-center gap-3">
          <span className="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary ring-1 ring-inset ring-primary/25 shadow-[0_0_18px_-6px_var(--primary)]">
            <BookOpenCheck className="size-[18px]" aria-hidden />
          </span>
          <p className="holo-eyebrow">Your study workspace</p>
        </div>
        <h1 className="max-w-2xl font-[family-name:var(--font-display)] text-4xl font-light leading-[1.1] tracking-tight sm:text-5xl">
          What do you want to <span className="holo-text font-normal">understand?</span>
        </h1>
        <p className="mt-4 max-w-xl text-sm leading-6 text-muted-foreground">
          Answers come from your textbook. Every sentence links to the passage it's based on, and the tutor tells you when a
          topic isn't in your course.
        </p>
      </div>

      <div className="holo-border mt-8 grid gap-5 rounded-2xl border border-border bg-card p-4 shadow-md sm:p-6">
        <div className="flex items-center gap-3 border-b border-border pb-4">
          <span className="font-mono text-xs text-primary" aria-hidden>01 /</span>
          <h2 className="text-sm font-medium">Start with your course</h2>
        </div>
        <ScopeSelector value={scope} onChange={onScope} />
        <Composer
          autoFocus
          value={draft}
          onValueChange={setDraft}
          onSubmit={ask}
          loading={start.isPending}
          disabled={!scope.maxChapter}
        />
      </div>

      {suggestions && suggestions.length > 0 && (
        <section className="mt-7" aria-labelledby="try-heading">
          <h2 id="try-heading" className="mb-3 flex items-center gap-2 text-xs font-medium text-muted-foreground">
            <Sparkles className="size-3.5 text-primary" aria-hidden />
            Try asking
          </h2>
          <div className="grid gap-2 sm:grid-cols-2">
            {suggestions.map((s, index) => (
              <button
                key={s.question}
                type="button"
                onClick={() => {
                  setDraft(s.question);
                  requestAnimationFrame(() => document.getElementById("composer")?.focus());
                }}
                className="group flex min-w-0 items-start gap-3 rounded-xl border border-border bg-card px-4 py-4 text-left text-[13px] transition-[border-color,background-color,box-shadow] hover:border-primary/40 hover:bg-primary/5 hover:shadow-[0_0_24px_-8px_var(--primary)]"
              >
                <span className="pt-0.5 font-mono text-[11px] text-faint" aria-hidden>
                  {String(index + 1).padStart(2, "0")}
                </span>
                <span className="min-w-0 flex-1 leading-relaxed">{s.question}</span>
                {isMockMode && TAG_LABEL[s.tag] && (
                  <Badge tone={TAG_LABEL[s.tag].tone} className="mt-px shrink-0">
                    {TAG_LABEL[s.tag].label}
                  </Badge>
                )}
                <ArrowUpRight className="mt-0.5 size-3.5 shrink-0 text-faint transition-colors group-hover:text-primary" aria-hidden />
              </button>
            ))}
          </div>
        </section>
      )}

      <section className="mt-10 border-t border-border pt-6" aria-labelledby="recent-heading">
        <div className="mb-4 flex items-center justify-between gap-3">
          <h2 id="recent-heading" className="text-sm font-medium">
            Recent conversations
          </h2>
          <Link to="/history" className="inline-flex shrink-0 items-center gap-1 text-xs text-muted-foreground hover:text-primary">
            View history
            <ArrowUpRight className="size-3.5" aria-hidden />
          </Link>
        </div>
        {isLoading ? (
          <div className="grid gap-2">
            <Skeleton className="h-16" />
            <Skeleton className="h-16" />
          </div>
        ) : !conversations?.length ? (
          <div className="flex items-center gap-3 rounded-xl border border-dashed border-border-strong bg-card/60 px-4 py-5 text-[13px] text-muted-foreground">
            <MessagesSquare className="size-4 shrink-0 text-primary" aria-hidden />
            Your conversations will appear here.
          </div>
        ) : (
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm">
            {conversations.slice(0, 6).map((c) => (
              <li key={c.id}>
                <Link to={`/ask/${c.id}`} className="group flex items-center gap-4 px-4 py-3 transition-colors hover:bg-surface">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[13px] font-medium">{c.last_question ?? "New conversation"}</p>
                    <p className="mt-0.5 truncate text-xs text-muted-foreground">
                      {c.textbook.title} · up to Chapter {c.scope_max_chapter.number} · {c.question_count} question
                      {c.question_count === 1 ? "" : "s"}
                    </p>
                  </div>
                  {c.last_outcome && <OutcomeBadge outcome={c.last_outcome} />}
                  <span className="hidden w-24 text-right text-xs text-faint sm:block">{timeAgo(c.updated_at)}</span>
                  <ArrowUpRight className="size-4 text-faint transition-colors group-hover:text-foreground" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </PageContainer>
  );
}
