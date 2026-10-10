import * as React from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";
import { BookOpen, Plus } from "lucide-react";
import { errorMessage } from "@/api/client";
import { useAskQuestion, useCancelRun, useConversation, useRun } from "@/api/queries";
import type { Question } from "@/api/types";
import { hasRole, useUser } from "@/app/auth";
import { usePageMeta } from "@/app/page-meta";
import { AnswerCard } from "@/components/domain/answer-card";
import { PipelineProgress } from "@/components/domain/pipeline-progress";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Avatar, Callout, Skeleton } from "@/components/ui/misc";
import { Composer } from "./Composer";

function Turn({ question, onRetry }: { question: Question; onRetry: (text: string) => void }) {
  const user = useUser();
  const { data: run } = useRun(question.run.id, true, question.run);
  const cancel = useCancelRun();
  const showTrace = hasRole(user, ["researcher"]);
  if (!run) return null;
  const active = run.status === "queued" || run.status === "running";
  return (
    <div className="grid gap-3">
      <div className="flex justify-end gap-2.5">
        <div className="max-w-[85%] rounded-2xl rounded-tr-md bg-subtle px-4 py-2.5 text-[14px] leading-relaxed">{question.text}</div>
        <Avatar name={user.display_name} className="mt-1 hidden sm:inline-flex" />
      </div>
      {active ? (
        <PipelineProgress
          run={run}
          onCancel={() => cancel.mutate(run.id, { onError: (e) => toast.error(errorMessage(e)) })}
          cancelling={cancel.isPending}
        />
      ) : (
        <AnswerCard run={run} showTrace={showTrace} onRetry={() => onRetry(question.text)} />
      )}
    </div>
  );
}

export default function ConversationPage() {
  const { conversationId } = useParams();
  const id = Number(conversationId);
  const { data, isLoading, isError, error } = useConversation(id);
  const ask = useAskQuestion(id);
  const bottomRef = React.useRef<HTMLDivElement>(null);
  const count = data?.questions.length ?? 0;

  const first = data?.questions[0]?.text;
  usePageMeta([{ label: "Ask", to: "/ask" }, { label: first ? (first.length > 48 ? `${first.slice(0, 48)}…` : first) : "Conversation" }]);

  React.useEffect(() => {
    if (count) bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [count]);

  function submit(text: string) {
    ask.mutate(text, { onError: (e) => toast.error(errorMessage(e)) });
  }

  if (isLoading) {
    return (
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6">
        <Skeleton className="ml-auto h-10 w-2/3 rounded-2xl" />
        <Skeleton className="mt-3 h-48 w-full" />
      </div>
    );
  }
  if (isError || !data) {
    return (
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6">
        <Callout tone="red" title="Couldn't load this conversation">
          {errorMessage(error)}
        </Callout>
      </div>
    );
  }

  return (
    <div className="flex min-h-[calc(100dvh-3.5rem)] flex-col">
      <div className="border-b border-border bg-surface/60">
        <div className="mx-auto flex w-full max-w-3xl flex-wrap items-center gap-2 px-4 py-2.5 sm:px-6">
          <Badge tone="outline" size="md">
            <BookOpen />
            {data.textbook.title}
          </Badge>
          <Badge tone="gray" size="md">
            Studied up to Chapter {data.scope_max_chapter.number}
            {data.scope_max_chapter.title ? ` · ${data.scope_max_chapter.title}` : ""}
          </Badge>
          <Button variant="secondary" size="xs" className="ml-auto" asChild>
            <Link to="/ask">
              <Plus />
              New conversation
            </Link>
          </Button>
        </div>
      </div>
      <div className="mx-auto grid w-full max-w-3xl flex-1 content-start gap-8 px-4 py-8 sm:px-6">
        {data.questions.map((q) => (
          <Turn key={q.id} question={q} onRetry={submit} />
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="sticky bottom-0 border-t border-border bg-background/85 backdrop-blur-md">
        <div className="mx-auto w-full max-w-3xl px-4 py-3 sm:px-6">
          <Composer onSubmit={submit} loading={ask.isPending} placeholder="Ask a follow-up question…" />
          <p className="mt-2 text-center text-[11px] text-faint">
            Answers are checked against {data.textbook.title}. Always confirm important facts with your teacher.
          </p>
        </div>
      </div>
    </div>
  );
}
