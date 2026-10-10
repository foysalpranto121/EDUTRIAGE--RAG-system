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
    <PageContainer className="max-w-3xl">
      <div className="pt-4 text-center sm:pt-10">
        <div className="mx-auto mb-5 flex size-11 items-center justify-center rounded-xl border border-border bg-surface shadow-sm">
          <BookOpenCheck className="size-5" />
        </div>
        <h1 className="text-3xl font-semibold tracking-tight">What do you want to understand?</h1>
        <p className="mx-auto mt-2 max-w-lg text-sm text-muted-foreground">
          Answers come from your textbook. Every sentence links to the passage it's based on, and the tutor tells you when a
          topic isn't in your course.
        </p>
      </div>

      <div className="mt-8 grid gap-4 rounded-2xl border border-border bg-surface p-4 shadow-sm sm:p-5">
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
        <section className="mt-6" aria-labelledby="try-heading">
          <h2 id="try-heading" className="mb-2.5 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <Sparkles className="size-3.5" />
            Try asking
          </h2>
          <div className="grid gap-2 sm:grid-cols-2">
            {suggestions.map((s) => (
              <button
                key={s.question}
                type="button"
                onClick={() => {
                  setDraft(s.question);
                  requestAnimationFrame(() => document.getElementById("composer")?.focus());
                }}
                className="group flex items-start justify-between gap-3 rounded-lg border border-border bg-background px-3.5 py-3 text-left text-[13px] shadow-sm transition-colors hover:border-border-strong hover:bg-surface"
              >
                <span className="font-medium leading-snug">{s.question}</span>
                {isMockMode && TAG_LABEL[s.tag] && (
                  <Badge tone={TAG_LABEL[s.tag].tone} className="mt-px shrink-0">
                    {TAG_LABEL[s.tag].label}
                  </Badge>
                )}
              </button>
            ))}
          </div>
        </section>
      )}

      <section className="mt-12" aria-labelledby="recent-heading">
        <div className="mb-3 flex items-center justify-between">
          <h2 id="recent-heading" className="text-sm font-semibold">
            Recent conversations
          </h2>
          <Link to="/history" className="text-[13px] text-muted-foreground hover:text-foreground">
            View history
          </Link>
        </div>
        {isLoading ? (
          <div className="grid gap-2">
            <Skeleton className="h-16" />
            <Skeleton className="h-16" />
          </div>
        ) : !conversations?.length ? (
          <div className="flex items-center gap-3 rounded-lg border border-dashed border-border-strong px-4 py-5 text-[13px] text-muted-foreground">
            <MessagesSquare className="size-4" />
            Your conversations will appear here.
          </div>
        ) : (
          <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-background shadow-sm">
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
