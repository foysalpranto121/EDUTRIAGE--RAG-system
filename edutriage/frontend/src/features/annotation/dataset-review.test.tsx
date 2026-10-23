import { describe, expect, it } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { AnnotationItem, AnnotationTask, DatasetItemReviews, DatasetReviewStatus } from "@/api/types";
import WorkspacePage from "./WorkspacePage";
import DatasetReviewPanel from "./DatasetReviewPanel";
import { datasetReviewLabels, initialDatasetReview } from "./DatasetReviewForm";
import { loginAs, renderApp } from "@/test/utils";
import { server } from "@/test/setup";

const task: AnnotationTask = {
  id: 91, type: "dataset_review", title: "Public science review", description: "Review provisional labels",
  guidelines: "Check the source and intended learner scope.", label_schema: { kind: "dataset_review", allow_comment: true },
  blind: false, status: "active", item_count: 1, my_done: 0, my_target: 1, created_at: "2026-10-22T00:00:00Z", created_by: "Researcher", annotators: [],
};
const item: AnnotationItem = {
  id: 19, task_id: task.id, position: 1,
  payload: {
    question: "Where does the Moon get its light?", options: ["The Sun", "Its own fire"], gold_answer: "The Sun",
    public_review: {
      schema_version: 1, corpus_version_id: 5, record_sha256: "a".repeat(64), source_manifest_sha256: "b".repeat(64),
      record: { slice: "S5", is_answerable: true, has_false_premise: false, gold_answer: "The Sun", gold_option: "A" },
      textbook: { id: 8, title: "Public Science Textbook" }, original_scope: { id: 71, number: 2, title: "Light" },
      evidence: [{ chunk_id: 21, lesson_id: 11, chapter_id: 71, text: "The Moon reflects sunlight.", source: "TQA" }],
    },
  },
};

function workspace(next = { item, done: 0, total: 1 }, denied = false) {
  loginAs("annotator");
  server.use(
    http.get("*/api/v1/annotation-tasks/91/", () => HttpResponse.json(task)),
    http.get("*/api/v1/annotation-tasks/91/next-item/", () => denied ? HttpResponse.json({ message: "Task is not active or assigned." }, { status: 403 }) : HttpResponse.json(next)),
  );
  return renderApp(<WorkspacePage />, { route: "/annotate/91", routePath: "/annotate/:taskId" });
}

async function approve(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(screen.getByLabelText("Review decision"), "approve");
  await user.click(screen.getByLabelText(/I checked the evidence/));
  await user.click(screen.getByLabelText(/I checked the learner scope/));
  await user.type(screen.getByLabelText("Review rationale"), "The passage supports sunlight and the selected chapter is in scope.");
}

const suggested: AnnotationItem = {
  ...item,
  payload: {
    ...item.payload,
    assistance: {
      schema_version: 1, kind: "model_suggestion_not_a_label", prompt_version: "review-suggestion-v1",
      model: { name: "qwen2.5-7b-instruct", server: "http://127.0.0.1:8081", model_path: null, build: null },
      created_at: "2026-10-23T00:00:00Z", consistent: true,
      suggestion: {
        rationale: "S1 says the Moon reflects sunlight; no learner passage contradicts it.", answering_passage: "L1",
        decision: "approve", slice: "S1", is_answerable: true, has_false_premise: false, false_premise_statement: "",
        gold_answer: "Sunlight reflected by the Moon", concerns: ["The choices are very easy."],
      },
      learner_passages: [{ ref: "L1", chunk_id: 33, textbook: "Earth Science", lesson: "The Moon", chapter_number: 4, text: "Moonlight is sunlight reflected off the Moon's surface.", score: 0.91 }],
    },
  },
};

describe("Dataset review workspace", () => {
  it("copies a model suggestion into the form but leaves both checks to the reviewer", async () => {
    const user = userEvent.setup();
    workspace({ item: suggested, done: 0, total: 1 });
    expect(await screen.findByRole("heading", { name: /Model suggestion/ })).toBeInTheDocument();
    expect(screen.getByText("Moonlight is sunlight reflected off the Moon's surface.")).toBeInTheDocument();
    expect(screen.getByText("Answers the question, per the model")).toBeInTheDocument();
    expect(screen.getByLabelText("Review decision")).toHaveValue("");

    await user.click(screen.getByRole("button", { name: /Use this suggestion/ }));

    expect(screen.getByLabelText("Review decision")).toHaveValue("approve");
    expect(screen.getByLabelText("Research slice")).toHaveValue("S1");
    expect(screen.getByLabelText("Reviewed gold answer")).toHaveValue("Sunlight reflected by the Moon");
    expect(screen.getByLabelText("Review rationale")).toHaveValue("S1 says the Moon reflects sunlight; no learner passage contradicts it.");
    expect(screen.getByLabelText(/I checked the evidence/)).not.toBeChecked();
    expect(screen.getByLabelText(/I checked the learner scope/)).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Save and next" })).toBeDisabled();

    await user.click(screen.getByLabelText(/I checked the evidence/));
    await user.click(screen.getByLabelText(/I checked the learner scope/));
    expect(screen.getByRole("button", { name: "Save and next" })).toBeEnabled();
  });

  it("uses the suggestion with U and ticks both checks only when the reviewer presses V", async () => {
    const user = userEvent.setup();
    workspace({ item: suggested, done: 0, total: 1 });
    await screen.findByRole("heading", { name: /Model suggestion/ });
    await user.keyboard("u");
    expect(screen.getByLabelText("Review decision")).toHaveValue("approve");
    expect(screen.getByLabelText(/I checked the evidence/)).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Save and next" })).toBeDisabled();
    await user.keyboard("v");
    expect(screen.getByLabelText(/I checked the evidence/)).toBeChecked();
    expect(screen.getByLabelText(/I checked the learner scope/)).toBeChecked();
    expect(screen.getByRole("button", { name: "Save and next" })).toBeEnabled();
  });

  it("says held questions wait for the researcher", async () => {
    workspace({ item: null, done: 802, total: 1635, held_slices: ["S4"], held: 833 } as never);
    expect(await screen.findByText("You've reviewed every open question")).toBeInTheDocument();
    expect(screen.getByText(/833 S4 questions are on hold/)).toBeInTheDocument();
    expect(screen.getByText(/S4 on hold \(833\)/)).toBeInTheDocument();
  });

  it("shows no suggestion panel when the item has none", async () => {
    workspace();
    await screen.findByText("Your dataset review");
    expect(screen.queryByRole("heading", { name: /Model suggestion/ })).not.toBeInTheDocument();
  });

  it("shows source choices and evidence without pre-approving provisional labels", async () => {
    workspace();
    await screen.findByText("Your dataset review");
    expect(screen.getByRole("list", { name: "Answer choices" })).toHaveTextContent("Its own fire");
    expect(screen.getByText("The Moon reflects sunlight.")).toBeInTheDocument();
    expect(screen.getByText("Public Science Textbook")).toBeInTheDocument();
    expect(screen.getByLabelText("Review decision")).toHaveValue("");
    expect(screen.getByLabelText(/I checked the evidence/)).not.toBeChecked();
    expect(screen.getByLabelText(/I checked the learner scope/)).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Save and next" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Skip/ })).not.toBeInTheDocument();
  });

  it("does not submit a skipped review using the old S shortcut", async () => {
    const user = userEvent.setup();
    let saved = false;
    server.use(http.post("*/api/v1/annotation-items/19/annotations/", () => { saved = true; return HttpResponse.json({ item: null, done: 1, total: 1 }); }));
    workspace();
    await screen.findByText("Your dataset review");
    await user.keyboard("s");
    expect(saved).toBe(false);
  });

  it("requires explicit checks and stores corrected human labels, resetting the next item", async () => {
    const user = userEvent.setup();
    let saved: Record<string, unknown> | null = null;
    server.use(http.post("*/api/v1/annotation-items/19/annotations/", async ({ request }) => {
      saved = await request.json() as Record<string, unknown>;
      return HttpResponse.json({ item: { ...item, id: 20, position: 2 }, done: 1, total: 2 });
    }));
    workspace();
    await screen.findByText("Your dataset review");
    await user.selectOptions(screen.getByLabelText("Review decision"), "approve");
    await user.type(screen.getByLabelText("Review rationale"), "Checked the source.");
    expect(screen.getByRole("button", { name: "Save and next" })).toBeDisabled();
    await user.click(screen.getByLabelText(/I checked the evidence/));
    await user.click(screen.getByLabelText(/I checked the learner scope/));
    await user.selectOptions(screen.getByLabelText("Research slice"), "S1");
    await user.click(screen.getByRole("button", { name: "Save and next" }));
    await waitFor(() => expect(saved).not.toBeNull());
    expect(saved).toMatchObject({ labels: { decision: "approve", slice: "S1", scope_max_chapter_id: 71, is_answerable: true, evidence_verified: true, scope_verified: true, rationale: "Checked the source." } });
    await waitFor(() => expect(screen.getByLabelText("Review decision")).toHaveValue(""));
    expect(screen.getByLabelText(/I checked the evidence/)).not.toBeChecked();
  });

  it("supports rejecting an unusable record without inventing corrected labels", async () => {
    const user = userEvent.setup();
    let saved: Record<string, unknown> | null = null;
    server.use(http.post("*/api/v1/annotation-items/19/annotations/", async ({ request }) => {
      saved = await request.json() as Record<string, unknown>;
      return HttpResponse.json({ item: null, done: 1, total: 1 });
    }));
    workspace();
    await screen.findByText("Your dataset review");
    await user.selectOptions(screen.getByLabelText("Review decision"), "reject");
    expect(screen.getByRole("button", { name: "Save and next" })).toBeDisabled();
    await user.type(screen.getByLabelText("Review rationale"), "The source evidence is insufficient.");
    await user.click(screen.getByRole("button", { name: "Save and next" }));
    await waitFor(() => expect(saved).not.toBeNull());
    expect(saved).toMatchObject({ labels: { decision: "reject", rationale: "The source evidence is insufficient." } });
    expect(Object.keys((saved as unknown as { labels: object }).labels)).toEqual(["decision", "rationale"]);
  });

  it("shows access errors instead of falsely reporting a finished review campaign", async () => {
    workspace(undefined, true);
    expect(await screen.findByText("Unable to open this task")).toBeInTheDocument();
    expect(screen.queryByText("You've finished this task")).not.toBeInTheDocument();
  });

  it("validates required false-premise statements, gold and positive chapter IDs", () => {
    const draft = { ...initialDatasetReview(item.payload), decision: "approve" as const, evidence_verified: true, scope_verified: true, rationale: "Checked." };
    expect(datasetReviewLabels({ ...draft, has_false_premise: true })).toBeNull();
    expect(datasetReviewLabels({ ...draft, gold_answer: "", gold_option: "" })).toBeNull();
    expect(datasetReviewLabels({ ...draft, scope_max_chapter_id: "0" })).toBeNull();
    expect(datasetReviewLabels({ ...draft, gold_option: "Answer A" })).toBeNull();
    expect(datasetReviewLabels({ ...draft, has_false_premise: true, false_premise_statement: "The Moon makes sunlight." })).not.toBeNull();
  });
});

function adjudication(annotations: DatasetItemReviews["annotations"], decision: DatasetItemReviews["decision"] = null) {
  const data: DatasetItemReviews = { item, annotations, decision, required_reviewers: 2 };
  const status: DatasetReviewStatus = { count: 1, next: null, previous: null, results: [{ id: item.id, position: 1, question: item.payload.question, review_count: annotations.length, decision }], summary: { total: 1, pending: annotations.length < 2 ? 1 : 0, ready_for_adjudication: annotations.length >= 2 && !decision ? 1 : 0, approved: decision?.labels.decision === "approve" ? 1 : 0, rejected: decision?.labels.decision === "reject" ? 1 : 0 } };
  server.use(
    http.get("*/api/v1/annotation-tasks/91/review-status/", () => HttpResponse.json(status)),
    http.get("*/api/v1/annotation-items/19/reviews/", () => HttpResponse.json(data)),
  );
  renderApp(<DatasetReviewPanel task={task} currentUserId={9} />);
  return data;
}

const reviews: DatasetItemReviews["annotations"] = [1, 2].map((id) => ({ id, annotator: id, annotator_name: `Reviewer ${id}`, labels: { decision: "approve", slice: "S1", rationale: "Evidence checked." }, comment: "", created_at: "2026-10-22T00:00:00Z" }));

describe("Researcher dataset adjudication", () => {
  it("blocks finalization until two real reviews exist", async () => {
    const user = userEvent.setup();
    adjudication(reviews.slice(0, 1));
    await user.click(await screen.findByRole("button", { name: /Where does the Moon/ }));
    expect(await screen.findByText(/At least 2 independent human reviews/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Record final researcher decision" })).toBeDisabled();
  });

  it("requires a separate explicit final decision and adjudication rationale", async () => {
    const user = userEvent.setup();
    const data = adjudication(reviews);
    let saved: Record<string, unknown> | null = null;
    server.use(http.post("*/api/v1/annotation-items/19/review-decision/", async ({ request }) => {
      saved = await request.json() as Record<string, unknown>;
      data.decision = { id: 4, labels: saved.labels as DatasetReviewDecisionLabels, adjudicated_by: 9, adjudicated_by_name: "Research lead", rationale: String(saved.rationale), created_at: "2026-10-22T00:00:00Z" };
      return HttpResponse.json(data.decision, { status: 201 });
    }));
    await user.click(await screen.findByRole("button", { name: /Where does the Moon/ }));
    await screen.findByText("Reviewer 1");
    expect(screen.getByLabelText("Review decision")).toHaveValue("");
    await approve(user);
    expect(screen.getByRole("button", { name: "Record final researcher decision" })).toBeDisabled();
    await user.type(screen.getByLabelText("Adjudication rationale"), "Both reviewers checked the same supported answer.");
    await user.click(screen.getByRole("button", { name: "Record final researcher decision" }));
    await waitFor(() => expect(saved).not.toBeNull());
    expect(saved).toMatchObject({ labels: { decision: "approve", scope_verified: true }, rationale: "Both reviewers checked the same supported answer." });
    expect(await screen.findByText("Final decision recorded")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record final researcher decision" })).not.toBeInTheDocument();
  });
});

type DatasetReviewDecisionLabels = Record<string, string | number | boolean>;
