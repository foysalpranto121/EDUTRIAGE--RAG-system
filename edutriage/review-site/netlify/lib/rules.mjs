// The review rules, kept in step with backend/apps/annotation/review_service.py.
// The main database checks every review again when it is imported.

export class RuleError extends Error {}

const fail = (message) => {
  throw new RuleError(message);
};

/** What each question type means for the two yes/no labels (see the review guidelines). */
export const SLICE_FLAGS = {
  S1: { is_answerable: true, has_false_premise: false },
  S2: { is_answerable: true, has_false_premise: false },
  S3: { is_answerable: true, has_false_premise: true },
  S4: { is_answerable: false, has_false_premise: false },
};

const text = (value, name, max) => {
  if (typeof value !== "string") fail(`${name} must be text.`);
  const trimmed = value.trim();
  if (trimmed.length > max) fail(`${name} is too long.`);
  return trimmed;
};

const plain = (value) => value.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

/** Turn what the reviewer filled in into the labels the main database expects. */
export function reviewLabels(task, item, input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) fail("The review is empty.");
  if (task.kind === "choice") {
    if (!task.labels.includes(input.label)) fail("Choose one of the answers.");
    return { label: input.label };
  }
  const rationale = text(input.rationale ?? "", "The reason", 10000);
  if (!rationale) fail("Write a short reason.");
  if (input.decision === "reject") return { decision: "reject", rationale };
  if (input.decision !== "approve") fail("Choose Approve or Reject.");
  const flags = Object.hasOwn(SLICE_FLAGS, input.slice) ? SLICE_FLAGS[input.slice] : null;
  if (!flags) fail("Choose the question type.");
  if (input.evidence_verified !== true || input.scope_verified !== true) {
    fail("Tick both checks before you approve.");
  }
  let answer = text(input.gold_answer ?? "", "The answer", 20000);
  let option = "";
  if (flags.is_answerable) {
    if (!answer) fail("Write the correct answer.");
    if (item.options.length) {
      // An unchanged option keeps its original letter when two choices read the same.
      const original = item.gold_option ? item.gold_option.charCodeAt(0) - 65 : -1;
      const index = item.options[original]?.trim() === answer
        ? original
        : item.options.findIndex((choice) => choice.trim() === answer);
      if (index < 0) fail("Pick the correct answer from the answer choices, or reject the question.");
      answer = item.options[index];
      option = String.fromCharCode(65 + index);
    }
  } else {
    answer = item.gold_answer;
    option = item.gold_option;
  }
  const premise = flags.has_false_premise
    ? text(input.false_premise_statement ?? "", "The false statement", 20000)
    : "";
  if (flags.has_false_premise && !premise) fail("Write the false statement.");
  // The prepared S3 answer only denies the statement; the dataset needs the textbook's fact as well.
  if (input.slice === "S3" && !item.options.length && plain(answer) === plain(item.gold_answer)) {
    fail("Add the true fact from the passage after the sentence in the correct answer.");
  }
  return {
    decision: "approve",
    slice: input.slice,
    ...flags,
    false_premise_statement: premise,
    gold_answer: answer,
    gold_option: option,
    scope_max_chapter_id: item.scope_max_chapter_id,
    evidence_verified: true,
    scope_verified: true,
    rationale,
  };
}

/** The question ids a reviewer was given, in queue order. `range` is [first, last], 1-based, or null. */
export function assignedItems(task, range) {
  if (!range) return [];
  return task.items.slice(range[0] - 1, range[1]);
}

/** Check a [first, last] range against the task; `null` means "not assigned". */
export function checkedRange(task, range) {
  if (range === null || range === undefined) return null;
  const total = task.items.length;
  const valid = Array.isArray(range) && range.length === 2 && range.every(Number.isInteger);
  if (!valid || range[0] < 1 || range[1] > total || range[0] > range[1]) {
    fail(`Use question numbers from 1 to ${total} for ${task.title}.`);
  }
  return range;
}
