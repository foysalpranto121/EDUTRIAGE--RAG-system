import { BookOpen, Lightbulb } from "lucide-react";
import type { ReviewAssistance } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout, Kbd } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

/**
 * A local model's suggestion for one dataset-review question, with the closest learner-corpus
 * passages (the reviewer's S4 search). An aid, not a label: "Use this suggestion" copies it into
 * the form, and the reviewer still verifies it and ticks both checks.
 */
export default function SuggestionPanel({ assistance, onUse }: { assistance: ReviewAssistance; onUse: () => void }) {
  const s = assistance.suggestion;
  const flags = [
    s.is_answerable ? "answerable" : "not answerable in the learner corpus",
    s.has_false_premise ? "false premise" : null,
  ].filter(Boolean);
  return (
    <section aria-labelledby="model-suggestion" className="grid gap-4 rounded-lg border border-purple-border bg-purple-bg/40 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="model-suggestion" className="flex items-center gap-2 text-[14px] font-semibold">
          <Lightbulb className="size-4 text-purple" />
          Model suggestion
          <span className="text-xs font-normal text-muted-foreground">an aid, not a label</span>
        </h2>
        <Button size="sm" variant="secondary" onClick={onUse}>
          Use this suggestion
          <Kbd className="ml-1">U</Kbd>
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <Badge tone={s.decision === "approve" ? "green" : "red"}>{s.decision === "approve" ? "Approve" : "Reject"}</Badge>
        {s.decision === "approve" && <Badge tone="blue">{s.slice}</Badge>}
        {s.decision === "approve" && <span className="text-muted-foreground">{flags.join(" · ")}</span>}
      </div>
      {!assistance.consistent && (
        <Callout tone="amber">These suggested labels contradict each other; the form will not accept them as they are.</Callout>
      )}
      <p className="text-[13px] leading-6">{s.rationale}</p>
      {s.has_false_premise && s.false_premise_statement && (
        <p className="text-[13px]">
          <span className="text-muted-foreground">False premise: </span>
          {s.false_premise_statement}
        </p>
      )}
      {s.gold_answer && (
        <p className="text-[13px]">
          <span className="text-muted-foreground">Suggested gold answer: </span>
          <span className="font-medium">{s.gold_answer}</span>
        </p>
      )}
      {s.concerns.length > 0 && (
        <ul className="list-disc pl-5 text-[13px] text-muted-foreground">
          {s.concerns.map((concern, i) => <li key={i}>{concern}</li>)}
        </ul>
      )}
      <div className="grid gap-2">
        <p className="text-xs font-medium text-muted-foreground">Closest passages in the learner corpus</p>
        {assistance.learner_passages.length === 0 && <p className="text-[13px] text-muted-foreground">The search found nothing.</p>}
        {assistance.learner_passages.map((passage) => {
          const answering = passage.ref === s.answering_passage;
          return (
            <div key={passage.chunk_id} className={cn("rounded-lg border bg-background p-3", answering ? "border-amber" : "border-border")}>
              <p className="mb-1 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                <span className="font-mono font-semibold text-foreground">{passage.ref}</span>
                <BookOpen className="size-3.5" />
                {passage.textbook} · {passage.lesson}
                {answering && <Badge tone="amber">Answers the question, per the model</Badge>}
              </p>
              <p className="text-[13px] leading-6">{passage.text}</p>
            </div>
          );
        })}
      </div>
      <p className="text-xs text-faint">
        {assistance.model.name ?? "Unknown model"} · {assistance.prompt_version}. Verify every field against the passages; the release records that you saw this suggestion.
      </p>
    </section>
  );
}
