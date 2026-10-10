import * as React from "react";
import { toast } from "sonner";
import { Info, Play } from "lucide-react";
import { errorMessage } from "@/api/client";
import { usePlayground, useRun, useSuggestedQuestions, useSystems } from "@/api/queries";
import type { PipelineRun } from "@/api/types";
import { usePageMeta } from "@/app/page-meta";
import { PageContainer } from "@/app/layout";
import { AnswerCard } from "@/components/domain/answer-card";
import { PipelineProgress } from "@/components/domain/pipeline-progress";
import { ScopeSelector, type Scope } from "@/components/domain/scope-selector";
import { SystemKindBadge } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Label, Textarea } from "@/components/ui/input";
import { Callout, EmptyState, PageHeader } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

function RunColumn({ initial }: { initial: PipelineRun }) {
  const { data: run } = useRun(initial.id, true, initial);
  if (!run) return null;
  const active = run.status === "queued" || run.status === "running";
  return (
    <div className="grid min-w-0 content-start gap-2">
      <div className="flex items-center justify-between gap-2 px-1">
        <span className="truncate text-[13px] font-semibold">{run.system_name}</span>
        <span className="font-mono text-xs text-muted-foreground">{run.system_key}</span>
      </div>
      {active ? <PipelineProgress run={run} /> : <AnswerCard run={run} compact feedback={false} showTrace />}
    </div>
  );
}

export default function PlaygroundPage() {
  usePageMeta([{ label: "Playground" }]);
  const { data: systems } = useSystems();
  const [scope, setScope] = React.useState<Scope>({ textbookId: undefined, maxChapter: undefined });
  const [question, setQuestion] = React.useState("");
  const [keys, setKeys] = React.useState<string[]>(["edutriage", "B9", "B3"]);
  const [runs, setRuns] = React.useState<PipelineRun[]>([]);
  const play = usePlayground();
  const { data: suggestions } = useSuggestedQuestions(scope.textbookId);
  const onScope = React.useCallback((s: Scope) => setScope(s), []);

  function run() {
    if (!question.trim()) return toast.error("Type a question first.");
    if (!scope.textbookId || !scope.maxChapter) return toast.error("Choose a textbook and chapter.");
    if (!keys.length) return toast.error("Choose at least one system.");
    play.mutate(
      { question, textbook_id: scope.textbookId, scope_max_chapter: scope.maxChapter, system_keys: keys },
      { onSuccess: (d) => setRuns(d.runs), onError: (e) => toast.error(errorMessage(e)) },
    );
  }

  const selectable = (systems ?? []).filter((s) => s.is_active && s.kind !== "mock");

  return (
    <PageContainer wide>
      <PageHeader title="Playground" description="Run one question through several systems and compare their answers side by side. Useful for qualitative examples in the paper." />
      <Card className="mt-6">
        <CardContent className="grid gap-5">
          <ScopeSelector value={scope} onChange={onScope} />
          <div className="grid gap-1.5">
            <Label htmlFor="pg-question">Question</Label>
            <Textarea
              id="pg-question"
              rows={2}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) run();
              }}
              placeholder="e.g. Why do heavier objects fall faster?"
            />
            {suggestions && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {suggestions.map((s) => (
                  <button
                    key={s.question}
                    type="button"
                    onClick={() => setQuestion(s.question)}
                    className="rounded-full border border-border px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:border-border-strong hover:text-foreground"
                  >
                    {s.question}
                  </button>
                ))}
              </div>
            )}
          </div>
          <div className="grid gap-2">
            <Label>Systems</Label>
            <div className="flex flex-wrap gap-2">
              {selectable.map((s) => {
                const on = keys.includes(s.key);
                return (
                  <button
                    key={s.key}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setKeys((k) => (on ? k.filter((x) => x !== s.key) : [...k, s.key]))}
                    className={cn(
                      "inline-flex h-8 items-center gap-2 rounded-md border px-2.5 text-[13px] transition-colors",
                      on ? "border-foreground bg-foreground text-background" : "border-border bg-background hover:bg-hover",
                    )}
                  >
                    <span className="font-mono text-xs opacity-70">{s.key}</span>
                    {s.key !== s.name && <span className="max-w-40 truncate">{s.name.replace(/^Ablation: /, "")}</span>}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Info className="size-3.5" />
              Runs share one GPU, so they are queued and run one after another.
            </p>
            <Button onClick={run} loading={play.isPending}>
              <Play />
              Run {keys.length} system{keys.length === 1 ? "" : "s"}
            </Button>
          </div>
        </CardContent>
      </Card>

      {runs.length === 0 ? (
        <EmptyState className="mt-6" icon={Play} title="No runs yet" description="Pick a question and systems, then run them to compare answers." />
      ) : (
        <>
          <div className={cn("mt-6 grid gap-4", runs.length === 1 ? "" : runs.length === 2 ? "lg:grid-cols-2" : "lg:grid-cols-2 xl:grid-cols-3")}>
            {runs.map((r) => (
              <RunColumn key={r.id} initial={r} />
            ))}
          </div>
          <Callout tone="gray" className="mt-4" title="Reading the comparison">
            Look for baselines that accept a false premise, answer beyond the learner's level, or answer out-of-syllabus questions
            without a flag. Open a trace to see which step caught the problem.
            {systems && (
              <span className="mt-2 flex flex-wrap gap-1">
                {runs.map((r) => {
                  const s = systems.find((x) => x.key === r.system_key);
                  return s ? <SystemKindBadge key={r.id} kind={s.kind} /> : null;
                })}
              </span>
            )}
          </Callout>
        </>
      )}
    </PageContainer>
  );
}
