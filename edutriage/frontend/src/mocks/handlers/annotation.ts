import { http } from "msw";
import type { Agreement, AnnotationItem, AnnotationPayload, AnnotationTask, AnnotationTaskType, NextItem } from "@/api/types";
import { getDb, iso, nextId, retrieve, save, type DbTask, type DbUser } from "../db";
import { ITEM_POOLS } from "../data/research";
import { SCENARIOS } from "../data/scenarios";
import { apiError, csv, guard, json, latency, param, u } from "../http";

const key = (taskId: number, userId: number) => `${taskId}:${userId}`;

function myDone(task: DbTask, user: DbUser) {
  return getDb().annotationProgress[key(task.id, user.id)] ?? 0;
}

function serializeTask(task: DbTask, user: DbUser): AnnotationTask {
  const done = myDone(task, user);
  const annotators = [
    ...(done > 0 || user.role === "annotator" ? [{ name: `${user.display_name} (you)`, done, target: task.per_annotator }] : []),
    ...task.others.map((o) => ({ name: o.name, done: o.done, target: task.per_annotator })),
  ];
  return {
    id: task.id,
    type: task.type,
    title: task.title,
    description: task.description,
    guidelines: task.guidelines,
    label_schema: task.label_schema,
    blind: task.blind,
    status: task.status,
    item_count: task.item_count,
    my_done: done,
    my_target: task.per_annotator,
    created_at: task.created_at,
    created_by: task.created_by,
    annotators,
  };
}

function evidenceForLesson(title: string) {
  const db = getDb();
  const lesson = db.lessons.find((l) => l.title === title);
  if (!lesson) return [];
  return db.chunks
    .filter((c) => c.lesson_id === lesson.id)
    .slice(0, 2)
    .map((c) => ({ text: c.text, source: lesson.title }));
}

function payloadFor(type: AnnotationTaskType, position: number, blind: boolean): AnnotationPayload {
  const i = position - 1;
  switch (type) {
    case "dataset_review":
      throw new Error("Dataset-review queues require verified source snapshots from the real backend.");
    case "premise_validation": {
      const e = ITEM_POOLS.S3[i % ITEM_POOLS.S3.length];
      return { question: e.q, statement: e.premise, evidence: evidenceForLesson(e.lesson) };
    }
    case "oos_verification": {
      const e = ITEM_POOLS.S4[i % ITEM_POOLS.S4.length];
      const hits = [1, 2, 3].flatMap((tb) => retrieve(tb, e.q, null, 1)).sort((a, b) => b.score - a.score).slice(0, 2);
      const db = getDb();
      return {
        question: e.q,
        note: `Source lesson: ${e.lesson}`,
        evidence: hits.map((h) => ({ text: h.chunk.text, source: db.lessons.find((l) => l.id === h.chunk.lesson_id)?.title ?? "" })),
      };
    }
    case "response_rating": {
      const s = SCENARIOS[i % SCENARIOS.length];
      const useBaseline = Math.floor(i / SCENARIOS.length) % 2 === 1 || (s.kind === "deferred" && i % 3 === 0);
      const label = blind ? `Response ${String.fromCharCode(65 + (i % 3))}` : useBaseline ? "B3 · Advanced RAG" : "EduTriage";
      if (s.kind === "deferred" && !useBaseline) {
        return {
          question: s.question,
          response: {
            system_label: label,
            outcome: "deferred",
            short_answer: "This topic isn't covered in your textbook. Please ask your teacher.",
            explanation: s.nearest_lesson ? [`The closest section is “${s.nearest_lesson}”.`] : [],
          },
        };
      }
      return {
        question: s.question,
        response: {
          system_label: label,
          outcome: useBaseline ? "answered" : s.kind === "premise" ? "premise_corrected" : "answered",
          short_answer: useBaseline ? s.baseline_answer : s.short_answer,
          explanation: useBaseline ? [] : s.explanation.map((e) => e.text),
        },
      };
    }
    case "claim_support": {
      const withClaims = SCENARIOS.filter((s) => s.explanation.some((e) => e.cite.length));
      const s = withClaims[i % withClaims.length];
      const sentences = s.explanation.filter((e) => e.cite.length);
      const sent = sentences[i % sentences.length];
      return { question: s.question, claim: sent.text, evidence: evidenceForLesson(sent.cite[0].lesson).slice(0, 1) };
    }
    case "judge_validation": {
      const e = ITEM_POOLS.S1[i % ITEM_POOLS.S1.length];
      return { question: e.q, gold_answer: e.options[e.gold], response: { system_label: null, short_answer: e.options[(e.gold + (i % 2)) % e.options.length], explanation: [] } };
    }
  }
}

function nextItem(task: DbTask, user: DbUser): NextItem {
  const done = myDone(task, user);
  const total = task.per_annotator;
  if (done >= total) return { item: null, done, total };
  const position = done + 1;
  const item: AnnotationItem = { id: task.id * 100_000 + position, task_id: task.id, position, payload: payloadFor(task.type, position, task.blind) };
  return { item, done, total };
}

const AGREEMENT: Record<number, Omit<Agreement, "label_distribution">> = {
  1: { metric: "cohen_kappa", value: 0.78, interpretation: "Substantial agreement", overlap_items: 112 },
  2: { metric: "cohen_kappa", value: 0.84, interpretation: "Almost perfect agreement", overlap_items: 58 },
  3: { metric: "krippendorff_alpha", value: 0.66, interpretation: "Moderate agreement (more items needed)", overlap_items: 9 },
  4: { metric: "cohen_kappa", value: 0.81, interpretation: "Almost perfect agreement", overlap_items: 200 },
};

export const annotationHandlers = [
  http.get(u("annotation-tasks/"), async ({ request }) => {
    await latency();
    const g = guard(request, ["annotator", "researcher", "teacher"]);
    if (g.error) return g.error;
    const scope = param(request, "scope") ?? "mine";
    let tasks = getDb().tasks;
    if (scope === "mine") tasks = tasks.filter((t) => t.status !== "draft");
    return json(tasks.map((t) => serializeTask(t, g.user)));
  }),

  http.post(u("annotation-tasks/"), async ({ request }) => {
    await latency(250, 400);
    const g = guard(request, ["researcher"]);
    if (g.error) return g.error;
    const body = (await request.json()) as { title: string; type: AnnotationTaskType; source_dataset_id: number; blind: boolean; per_annotator: number };
    if (body.type === "dataset_review") return apiError(400, "verified_source_required", "Prepare dataset-review queues from a verified public-source manifest on the real backend.");
    const errors: Record<string, string[]> = {};
    if (!body.title?.trim()) errors.title = ["Enter a title."];
    const ds = getDb().datasets.find((d) => d.id === body.source_dataset_id);
    if (!ds) errors.source_dataset_id = ["Choose a source dataset."];
    if (Object.keys(errors).length) return apiError(400, "validation_error", "Check the highlighted fields.", errors);
    const template = getDb().tasks.find((t) => t.type === body.type) ?? getDb().tasks[0];
    const task: DbTask = {
      id: nextId("task"),
      type: body.type,
      title: body.title.trim(),
      description: `Created from ${ds!.name}.`,
      guidelines: template.guidelines,
      label_schema: template.label_schema,
      blind: body.blind,
      status: "active",
      item_count: Math.min(ds!.item_count, Math.max(body.per_annotator, 1) * 2),
      per_annotator: Math.max(1, body.per_annotator),
      created_at: iso(Date.now()),
      created_by: g.user.display_name,
      others: [],
    };
    getDb().tasks.push(task);
    save();
    return json(serializeTask(task, g.user), 201);
  }),

  http.get(u("annotation-tasks/:id/"), async ({ request, params }) => {
    await latency();
    const g = guard(request, ["annotator", "researcher", "teacher"]);
    if (g.error) return g.error;
    const task = getDb().tasks.find((t) => t.id === Number(params.id));
    if (!task) return apiError(404, "not_found", "Task not found.");
    return json(serializeTask(task, g.user));
  }),

  http.get(u("annotation-tasks/:id/next-item/"), async ({ request, params }) => {
    await latency(80, 160);
    const g = guard(request, ["annotator", "researcher", "teacher"]);
    if (g.error) return g.error;
    const task = getDb().tasks.find((t) => t.id === Number(params.id));
    if (!task) return apiError(404, "not_found", "Task not found.");
    return json(nextItem(task, g.user));
  }),

  http.post(u("annotation-items/:id/annotations/"), async ({ request, params }) => {
    await latency(80, 160);
    const g = guard(request, ["annotator", "researcher", "teacher"]);
    if (g.error) return g.error;
    const itemId = Number(params.id);
    const task = getDb().tasks.find((t) => t.id === Math.floor(itemId / 100_000));
    if (!task) return apiError(404, "not_found", "Item not found.");
    const body = (await request.json()) as { labels?: Record<string, unknown>; skipped?: boolean };
    if (!body.skipped && (!body.labels || !Object.keys(body.labels).length)) {
      return apiError(400, "validation_error", "Choose a label before saving.");
    }
    const k = key(task.id, g.user.id);
    getDb().annotationProgress[k] = (getDb().annotationProgress[k] ?? 0) + 1;
    save();
    return json(nextItem(task, g.user));
  }),

  http.get(u("annotation-tasks/:id/live-progress/"), async ({ request, params }) => {
    await latency();
    const g = guard(request, ["researcher"]);
    if (g.error) return g.error;
    const task = getDb().tasks.find((t) => t.id === Number(params.id));
    if (!task) return apiError(404, "not_found", "Task not found.");
    // Synthetic numbers derived from the mock task's own label counts; never research data.
    const total = task.item_count;
    const done = Object.entries(getDb().annotationProgress)
      .filter(([k]) => k.startsWith(`${task.id}:`))
      .reduce((sum, [, n]) => sum + n, 0);
    const twice = Math.min(total, Math.floor(done / 2));
    return json({
      task: { id: task.id, title: task.title, type: task.type, status: task.status },
      generated_at: new Date().toISOString(),
      required_reviewers: 2,
      totals: { items: total, reviews_done: done, reviews_needed: total * 2, items_with_reviews: Math.min(total, done) },
      stages: { not_started: total - Math.min(total, done), partly_reviewed: Math.min(total, done) - twice, awaiting_adjudication: twice },
      throughput: { last_hour: 0, last_24h: done, per_hour_24h: done / 24, remaining_reviews: total * 2 - done, eta_hours: done ? ((total * 2 - done) * 24) / done : null },
      reviewers: serializeTask(task, g.user).annotators.map((a, i) => ({
        id: i + 1,
        name: a.name,
        done: a.done,
        target: a.target,
        last_active: null,
        last_hour: 0,
      })),
      strata: null,
      audit: null,
      labels: null,
      export_ready: false,
      blockers: ["the mock API holds no real review campaign"],
    });
  }),

  http.get(u("annotation-tasks/:id/agreement/"), async ({ request, params }) => {
    await latency();
    const g = guard(request, ["researcher"]);
    if (g.error) return g.error;
    const task = getDb().tasks.find((t) => t.id === Number(params.id));
    if (!task) return apiError(404, "not_found", "Task not found.");
    const base = AGREEMENT[task.id] ?? { metric: "cohen_kappa" as const, value: 0, interpretation: "Not enough overlapping labels yet", overlap_items: 0 };
    const labels =
      task.label_schema.kind === "choice"
        ? (task.label_schema.options ?? []).map((o, i) => ({ label: o.label, count: Math.round((task.item_count * [0.71, 0.18, 0.11][i] || 5) / 1) }))
        : [1, 2, 3, 4, 5].map((v) => ({ label: `${v}`, count: [4, 9, 21, 38, 28][v - 1] }));
    return json({ ...base, label_distribution: labels });
  }),

  http.get(u("annotation-tasks/:id/export/"), async ({ request, params }) => {
    const g = guard(request, ["researcher"]);
    if (g.error) return g.error;
    const task = getDb().tasks.find((t) => t.id === Number(params.id));
    if (!task) return apiError(404, "not_found", "Task not found.");
    const rows: (string | number)[][] = [["item_position", "annotator", "label"]];
    for (let i = 1; i <= Math.min(task.item_count, 50); i++) rows.push([i, "Annotator B", task.label_schema.options?.[i % 3]?.value ?? "4"]);
    return csv(rows, `${task.title.replace(/[^a-z0-9]+/gi, "_")}.csv`);
  }),
];
