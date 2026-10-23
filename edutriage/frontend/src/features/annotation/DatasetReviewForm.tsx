import * as React from "react";
import type { AnnotationPayload, ReviewSuggestion, Slice } from "@/api/types";
import { Field, Input, Textarea } from "@/components/ui/input";
import { Callout } from "@/components/ui/misc";

export interface DatasetReviewDraft {
  decision: "" | "approve" | "reject";
  slice: Slice;
  is_answerable: boolean;
  has_false_premise: boolean;
  false_premise_statement: string;
  gold_answer: string;
  gold_option: string;
  scope_max_chapter_id: string;
  evidence_verified: boolean;
  scope_verified: boolean;
  rationale: string;
}

export function initialDatasetReview(payload?: AnnotationPayload): DatasetReviewDraft {
  const original = payload?.public_review?.record;
  return {
    decision: "",
    slice: original?.slice ?? "S5",
    is_answerable: original?.is_answerable ?? true,
    has_false_premise: original?.has_false_premise ?? false,
    false_premise_statement: original?.false_premise_statement ?? "",
    gold_answer: original?.gold_answer ?? payload?.gold_answer ?? "",
    gold_option: original?.gold_option ?? "",
    scope_max_chapter_id: String(payload?.public_review?.original_scope.id ?? ""),
    evidence_verified: false,
    scope_verified: false,
    rationale: "",
  };
}

/**
 * Copy a model suggestion into the draft. The two verification checks are left exactly as they
 * were: only the reviewer can say they checked the evidence and the learner scope.
 */
export function applySuggestion(draft: DatasetReviewDraft, suggestion: ReviewSuggestion): DatasetReviewDraft {
  return {
    ...draft,
    decision: suggestion.decision,
    slice: suggestion.slice,
    is_answerable: suggestion.is_answerable,
    has_false_premise: suggestion.has_false_premise,
    false_premise_statement: suggestion.false_premise_statement.trim() || draft.false_premise_statement,
    gold_answer: suggestion.gold_answer.trim() || draft.gold_answer,
    rationale: suggestion.rationale.trim(),
  };
}

/**
 * Start the researcher's decision from one reviewer's labels. As with a suggestion, the two
 * verification checks are left unticked: only the person deciding can say they made them.
 */
export function draftFromLabels(labels: Record<string, string | number | boolean>, payload?: AnnotationPayload): DatasetReviewDraft {
  const base = initialDatasetReview(payload);
  const text = (key: string, fallback: string) => (typeof labels[key] === "string" ? String(labels[key]) : fallback);
  const flag = (key: string, fallback: boolean) => (typeof labels[key] === "boolean" ? Boolean(labels[key]) : fallback);
  if (labels.decision === "reject") return { ...base, decision: "reject", rationale: text("rationale", "") };
  return {
    ...base,
    decision: labels.decision === "approve" ? "approve" : "",
    slice: typeof labels.slice === "string" ? (labels.slice as Slice) : base.slice,
    is_answerable: flag("is_answerable", base.is_answerable),
    has_false_premise: flag("has_false_premise", base.has_false_premise),
    false_premise_statement: text("false_premise_statement", base.false_premise_statement),
    gold_answer: text("gold_answer", base.gold_answer),
    gold_option: text("gold_option", base.gold_option),
    scope_max_chapter_id: labels.scope_max_chapter_id === undefined ? base.scope_max_chapter_id : String(labels.scope_max_chapter_id),
    rationale: text("rationale", ""),
  };
}

export function datasetReviewLabels(draft: DatasetReviewDraft): Record<string, string | number | boolean> | null {
  if (!draft.decision || !draft.rationale.trim()) return null;
  if (draft.decision === "reject") return { decision: "reject", rationale: draft.rationale.trim() };
  const scope = Number(draft.scope_max_chapter_id);
  if (!Number.isInteger(scope) || scope <= 0 || !draft.evidence_verified || !draft.scope_verified) return null;
  if (draft.is_answerable && !draft.gold_answer.trim() && !draft.gold_option.trim()) return null;
  if (draft.has_false_premise && !draft.false_premise_statement.trim()) return null;
  if (draft.gold_option.trim() && !/^[A-Z]$/.test(draft.gold_option.trim().toUpperCase())) return null;
  return {
    ...draft,
    decision: "approve",
    scope_max_chapter_id: scope,
    false_premise_statement: draft.false_premise_statement.trim(),
    gold_answer: draft.gold_answer.trim(),
    gold_option: draft.gold_option.trim().toUpperCase(),
    rationale: draft.rationale.trim(),
  };
}

const selectStyle = "h-9 w-full rounded-lg border border-border bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
const SLICES: { value: Slice; label: string }[] = [
  { value: "S1", label: "S1 · Answerable, direct" },
  { value: "S2", label: "S2 · Answerable, multi-hop" },
  { value: "S3", label: "S3 · False premise" },
  { value: "S4", label: "S4 · Out of syllabus" },
  { value: "S5", label: "S5 · Mixed" },
];

export default function DatasetReviewForm({ value, onChange, disabled = false }: {
  value: DatasetReviewDraft;
  onChange: React.Dispatch<React.SetStateAction<DatasetReviewDraft>>;
  disabled?: boolean;
}) {
  const prefix = React.useId();
  function update<K extends keyof DatasetReviewDraft>(key: K, next: DatasetReviewDraft[K]) {
    onChange((current) => ({ ...current, [key]: next }));
  }
  return (
    <fieldset disabled={disabled} className="grid gap-4 disabled:opacity-60">
      <Callout tone="amber">These are provisional upstream labels. Approval needs your evidence and learner-scope checks; it does not freeze a research release.</Callout>
      <Field label="Review decision" htmlFor={`${prefix}-decision`}>
        <select id={`${prefix}-decision`} value={value.decision} onChange={(e) => update("decision", e.target.value as DatasetReviewDraft["decision"])} className={selectStyle}>
          <option value="">Choose after reviewing…</option>
          <option value="approve">Approve with the labels below</option>
          <option value="reject">Reject this record</option>
        </select>
      </Field>
      {value.decision !== "reject" && <>
        <Field label="Research slice" htmlFor={`${prefix}-slice`}>
          <select id={`${prefix}-slice`} value={value.slice} onChange={(e) => update("slice", e.target.value as Slice)} className={selectStyle}>
            {SLICES.map((slice) => <option key={slice.value} value={slice.value}>{slice.label}</option>)}
          </select>
        </Field>
        <label className="flex items-start gap-2 text-[13px]">
          <input type="checkbox" className="mt-0.5 accent-primary" checked={value.is_answerable} onChange={(e) => update("is_answerable", e.target.checked)} />
          Answerable within the selected learner scope
        </label>
        <label className="flex items-start gap-2 text-[13px]">
          <input type="checkbox" className="mt-0.5 accent-primary" checked={value.has_false_premise} onChange={(e) => update("has_false_premise", e.target.checked)} />
          Contains a false premise
        </label>
        {value.has_false_premise && <Field label="False-premise statement" htmlFor={`${prefix}-premise`}>
          <Textarea id={`${prefix}-premise`} value={value.false_premise_statement} onChange={(e) => update("false_premise_statement", e.target.value)} rows={2} />
        </Field>}
        <Field label="Reviewed gold answer" htmlFor={`${prefix}-gold`} hint="Correct the upstream answer only when the evidence supports it.">
          <Textarea id={`${prefix}-gold`} value={value.gold_answer} onChange={(e) => update("gold_answer", e.target.value)} rows={2} />
        </Field>
        <Field label="Gold option letter" htmlFor={`${prefix}-option`} hint="Optional for free-text questions; A, B, C… must match the displayed choices.">
          <Input id={`${prefix}-option`} value={value.gold_option} onChange={(e) => update("gold_option", e.target.value)} maxLength={1} className="w-20 uppercase" />
        </Field>
        <Field label="Learner-scope chapter ID" htmlFor={`${prefix}-scope`} hint="Database chapter ID, not the chapter number. It must belong to this record’s textbook.">
          <Input id={`${prefix}-scope`} type="number" min={1} step={1} value={value.scope_max_chapter_id} onChange={(e) => update("scope_max_chapter_id", e.target.value)} />
        </Field>
        <label className="flex items-start gap-2 rounded-lg border border-border p-3 text-[13px]">
          <input type="checkbox" className="mt-0.5 accent-primary" checked={value.evidence_verified} onChange={(e) => update("evidence_verified", e.target.checked)} />
          I checked the evidence and reviewed answer against the source passages.
        </label>
        <label className="flex items-start gap-2 rounded-lg border border-border p-3 text-[13px]">
          <input type="checkbox" className="mt-0.5 accent-primary" checked={value.scope_verified} onChange={(e) => update("scope_verified", e.target.checked)} />
          I checked the learner scope, answerability, premise and research slice.
        </label>
      </>}
      <Field label="Review rationale" htmlFor={`${prefix}-rationale`} hint="Required for both approval and rejection; explain the source/scope checks or corrections.">
        <Textarea id={`${prefix}-rationale`} value={value.rationale} onChange={(e) => update("rationale", e.target.value)} rows={3} />
      </Field>
    </fieldset>
  );
}
