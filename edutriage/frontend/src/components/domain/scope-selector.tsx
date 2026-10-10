import * as React from "react";
import { useTextbooks, useTextbookStructure } from "@/api/queries";
import { Label } from "@/components/ui/input";
import { Select } from "@/components/ui/form-controls";
import { Skeleton } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

export interface Scope {
  textbookId: number | undefined;
  maxChapter: number | undefined;
}

/** Textbook + "studied up to chapter N" selector (the learner scope). */
export function ScopeSelector({
  value,
  onChange,
  className,
  layout = "row",
}: {
  value: Scope;
  onChange: (s: Scope) => void;
  className?: string;
  layout?: "row" | "stack";
}) {
  const { data: textbooks, isLoading } = useTextbooks();
  const ready = (textbooks ?? []).filter((t) => t.status === "ready");
  const { data: structure } = useTextbookStructure(value.textbookId);

  React.useEffect(() => {
    if (!value.textbookId && ready.length) onChange({ textbookId: ready[0].id, maxChapter: undefined });
  }, [ready, value.textbookId, onChange]);

  React.useEffect(() => {
    if (structure && value.textbookId === structure.textbook.id && value.maxChapter == null && structure.chapters.length) {
      onChange({ textbookId: value.textbookId, maxChapter: structure.chapters[structure.chapters.length - 1].number });
    }
  }, [structure, value, onChange]);

  if (isLoading) return <Skeleton className="h-9 w-full max-w-xl" />;

  return (
    <div className={cn(layout === "row" ? "grid gap-3 sm:grid-cols-2" : "grid gap-3", className)}>
      <div className="grid gap-1.5">
        <Label htmlFor="scope-textbook">Textbook</Label>
        <Select
          id="scope-textbook"
          value={value.textbookId ? String(value.textbookId) : undefined}
          onValueChange={(v) => onChange({ textbookId: Number(v), maxChapter: undefined })}
          options={ready.map((t) => ({
            value: String(t.id),
            label: t.title,
            description: `${t.subject}${t.grade_level ? ` · Grade ${t.grade_level}` : ""}`,
          }))}
          placeholder="Choose a textbook"
        />
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="scope-chapter">Studied up to</Label>
        <Select
          id="scope-chapter"
          value={value.maxChapter ? String(value.maxChapter) : undefined}
          onValueChange={(v) => onChange({ textbookId: value.textbookId, maxChapter: Number(v) })}
          disabled={!structure}
          options={(structure?.chapters ?? []).map((c) => ({ value: String(c.number), label: `Chapter ${c.number} · ${c.title}` }))}
          placeholder="Choose a chapter"
        />
      </div>
    </div>
  );
}
