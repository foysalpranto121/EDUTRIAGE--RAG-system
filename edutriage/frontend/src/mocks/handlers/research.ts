import { http } from "msw";
import type { CompareData, FailureType, Slice, SystemConfig } from "@/api/types";
import { getDb, iso, nextId, save, textbookById, uuid, type DbDataset, type DbExperiment } from "../db";
import { materializeRun } from "../pipeline";
import { apiError, csv, guard, json, latency, paginate, param, u } from "../http";
import {
  breakdown,
  datasetItem,
  findExperiment,
  generateResults,
  progress,
  riskCoverage,
  serializeDataset,
  serializeExperiment,
} from "../experiments";
import { createRun } from "../runs";

const RESEARCH = ["researcher" as const];

/* ---------- systems ---------- */
const serializeSystem = (s: ReturnType<typeof getDb>["systems"][number]): SystemConfig => ({
  id: s.id,
  key: s.key,
  name: s.name,
  description: s.description,
  kind: s.kind,
  params: s.params,
  is_active: s.is_active,
  est_seconds_per_question: s.est,
});

/* ---------- handlers ---------- */
export const researchHandlers = [
  http.get(u("systems/"), async ({ request }) => {
    await latency();
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    return json(getDb().systems.map(serializeSystem));
  }),

  http.patch(u("systems/:id/"), async ({ request, params }) => {
    await latency();
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const s = getDb().systems.find((x) => x.id === Number(params.id));
    if (!s) return apiError(404, "not_found", "System not found.");
    const body = (await request.json()) as { is_active?: boolean };
    if (typeof body.is_active === "boolean") s.is_active = body.is_active;
    save();
    return json(serializeSystem(s));
  }),

  http.get(u("datasets/"), async ({ request }) => {
    await latency();
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    return json(getDb().datasets.map(serializeDataset));
  }),

  http.post(u("datasets/import/"), async ({ request }) => {
    await latency(500, 800);
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const form = await request.formData();
    const name = String(form.get("name") ?? "").trim();
    const file = form.get("file");
    const errors: Record<string, string[]> = {};
    if (!name) errors.name = ["Enter a name."];
    if (!file || typeof file === "string") errors.file = ["Choose a JSONL or CSV file."];
    if (Object.keys(errors).length) return apiError(400, "validation_error", "Check the highlighted fields.", errors);
    const text = await (file as File).text();
    const lines = text.split(/\r?\n/).filter((l) => l.trim()).length;
    const isCsv = (file as File).name.toLowerCase().endsWith(".csv");
    const d: DbDataset = {
      id: nextId("dataset"),
      name,
      slice: (String(form.get("slice")) as Slice) || "S1",
      split: (String(form.get("split")) as DbDataset["split"]) || "test",
      source: `Imported (${(file as File).name})`,
      item_count: Math.max(1, isCsv ? lines - 1 : lines),
      corpus: String(form.get("corpus") ?? "TQA full · v1"),
      description: "Imported from file.",
      created_at: iso(Date.now()),
    };
    getDb().datasets.push(d);
    save();
    return json(serializeDataset(d), 201);
  }),

  http.get(u("datasets/:id/"), async ({ request, params }) => {
    await latency();
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const d = getDb().datasets.find((x) => x.id === Number(params.id));
    if (!d) return apiError(404, "not_found", "Dataset not found.");
    return json(serializeDataset(d));
  }),

  http.get(u("datasets/:id/items/"), async ({ request, params }) => {
    await latency();
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const d = getDb().datasets.find((x) => x.id === Number(params.id));
    if (!d) return apiError(404, "not_found", "Dataset not found.");
    const search = (param(request, "search") ?? "").toLowerCase();
    const filter = param(request, "filter");
    let items = Array.from({ length: d.item_count }, (_, j) => datasetItem(d, j));
    if (search) items = items.filter((i) => i.question.toLowerCase().includes(search) || i.external_id.includes(search));
    if (filter === "answerable") items = items.filter((i) => i.is_answerable);
    if (filter === "unanswerable") items = items.filter((i) => !i.is_answerable);
    if (filter === "false_premise") items = items.filter((i) => i.has_false_premise);
    return json(paginate(items, request));
  }),

  http.get(u("experiments/compare/"), async ({ request }) => {
    await latency(150, 300);
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const ids = (param(request, "ids") ?? "").split(",").filter(Boolean);
    const exps = ids.map(findExperiment).filter((e): e is DbExperiment => !!e);
    const curves = exps.map((e) => riskCoverage(generateResults(e).slice(0, progress(e).done)));
    const risk_coverage = (curves[0] ?? []).map((pt, i) => {
      const row: Record<string, number> = { coverage: pt.coverage };
      exps.forEach((e, k) => (row[e.id] = curves[k][i]?.risk ?? 0));
      return row as CompareData["risk_coverage"][number];
    });
    const types: FailureType[] = ["retrieval_miss", "grounding_failure", "compositional_gap", "partial_hallucination", "false_premise", "scope_drift", "out_of_syllabus"];
    const failure_types = types.map((ft) => {
      const row: Record<string, number | string> = { failure_type: ft };
      exps.forEach((e) => (row[e.id] = generateResults(e).slice(0, progress(e).done).filter((r) => r.failure === ft).length));
      return row as CompareData["failure_types"][number];
    });
    const slices: Slice[] = ["S1", "S2", "S3", "S4", "S5"];
    const per_slice = slices.map((slice) => {
      const row: Record<string, number | string> = { slice };
      exps.forEach((e) => {
        const b = breakdown(e).find((x) => x.slice === slice);
        row[e.id] = b ? b.accuracy : 0;
      });
      return row as CompareData["per_slice"][number];
    });
    const data: CompareData = { experiments: exps.map(serializeExperiment), risk_coverage, failure_types, per_slice };
    return json(data);
  }),

  http.get(u("experiments/"), async ({ request }) => {
    await latency();
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const status = param(request, "status");
    let list = getDb().experiments.map(serializeExperiment);
    if (status && status !== "all") list = list.filter((e) => e.status === status);
    list.sort((a, b) => b.created_at.localeCompare(a.created_at));
    return json(list);
  }),

  http.post(u("experiments/"), async ({ request }) => {
    await latency(250, 450);
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const body = (await request.json()) as {
      name: string;
      system_key: string;
      dataset_ids: number[];
      corpus_version_id: number;
      generator_model: string;
      seed: number;
      notes: string;
      start: boolean;
    };
    const db = getDb();
    const errors: Record<string, string[]> = {};
    if (!body.name?.trim()) errors.name = ["Enter a name."];
    if (!body.dataset_ids?.length) errors.dataset_ids = ["Choose at least one dataset."];
    const sys = db.systems.find((s) => s.key === body.system_key);
    if (!sys) errors.system_key = ["Choose a system."];
    if (Object.keys(errors).length) return apiError(400, "validation_error", "Check the highlighted fields.", errors);
    const corpus = db.corpus.find((c) => c.id === body.corpus_version_id);
    const e: DbExperiment = {
      id: uuid(),
      name: body.name.trim(),
      system_key: body.system_key,
      dataset_ids: body.dataset_ids,
      corpus_version: corpus?.name ?? "TQA full · v1",
      generator_model: body.generator_model,
      seed: body.seed,
      status: body.start ? "running" : "draft",
      created_at: iso(Date.now()),
      started_at_ms: body.start ? Date.now() : null,
      finished_at: null,
      created_by: g.user.display_name,
      notes: body.notes ?? "",
      ms_per_item: 350,
      done_offset: 0,
    };
    db.experiments.push(e);
    save();
    return json(serializeExperiment(e), 201);
  }),

  http.get(u("experiments/:id/"), async ({ request, params }) => {
    await latency(60, 140);
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const e = findExperiment(String(params.id));
    if (!e) return apiError(404, "not_found", "Experiment not found.");
    return json(serializeExperiment(e));
  }),

  ...(["start", "cancel", "resume"] as const).map((action) =>
    http.post(u(`experiments/:id/${action}/`), async ({ request, params }) => {
      await latency(200, 350);
      const g = guard(request, RESEARCH);
      if (g.error) return g.error;
      const e = findExperiment(String(params.id));
      if (!e) return apiError(404, "not_found", "Experiment not found.");
      const { done } = progress(e);
      if (action === "cancel" && e.status === "running") {
        e.status = "cancelled";
        e.done_offset = done;
        e.fail_at = done;
        e.finished_at = iso(Date.now());
        e.started_at_ms = e.started_at_ms ?? Date.now();
      } else if ((action === "start" && e.status === "draft") || (action === "resume" && (e.status === "cancelled" || e.status === "failed"))) {
        e.done_offset = action === "resume" ? (e.fail_at ?? e.done_offset) : 0;
        e.fail_at = undefined;
        e.status = "running";
        e.started_at_ms = Date.now();
        e.finished_at = null;
        e.ms_per_item = Math.min(e.ms_per_item, 350);
      } else {
        return apiError(409, "invalid_state", `Cannot ${action} an experiment that is ${e.status}.`);
      }
      save();
      return json(serializeExperiment(e));
    }),
  ),

  http.post(u("experiments/:id/metrics/recompute/"), async ({ request, params }) => {
    await latency(600, 900);
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const e = findExperiment(String(params.id));
    if (!e) return apiError(404, "not_found", "Experiment not found.");
    return json(serializeExperiment(e));
  }),

  http.get(u("experiments/:id/results/"), async ({ request, params }) => {
    await latency(80, 180);
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const e = findExperiment(String(params.id));
    if (!e) return apiError(404, "not_found", "Experiment not found.");
    const { done } = progress(e);
    let rows = generateResults(e).slice(0, done);
    const slice = param(request, "slice");
    const outcome = param(request, "outcome");
    const correct = param(request, "correct");
    const harmful = param(request, "harmful");
    if (slice && slice !== "all") rows = rows.filter((r) => r.slice === slice);
    if (outcome && outcome !== "all") rows = rows.filter((r) => r.outcome === outcome);
    if (correct === "true" || correct === "false") rows = rows.filter((r) => String(r.is_correct) === correct);
    if (harmful === "true" || harmful === "false") rows = rows.filter((r) => String(r.is_harmful) === harmful);
    const page = paginate(rows, request, 25);
    return json({ ...page, results: page.results.map(({ confidence: _c, failure: _f, ...r }) => r) });
  }),

  http.get(u("experiments/:id/breakdown/"), async ({ request, params }) => {
    await latency();
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const e = findExperiment(String(params.id));
    if (!e) return apiError(404, "not_found", "Experiment not found.");
    return json(breakdown(e));
  }),

  http.get(u("experiments/:id/export/"), async ({ request, params }) => {
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const e = findExperiment(String(params.id));
    if (!e) return apiError(404, "not_found", "Experiment not found.");
    const rows = generateResults(e).slice(0, progress(e).done);
    return csv(
      [
        ["item_id", "slice", "question", "outcome", "predicted_answer", "gold_answer", "is_correct", "is_harmful", "abstained", "premise_detected", "osr", "latency_ms", "llm_calls", "judge_source"],
        ...rows.map((r) => [r.item_id, r.slice, r.question, r.outcome, r.predicted_answer, r.gold_answer, r.is_correct, r.is_harmful, r.abstained, r.premise_detected, r.osr, r.latency_ms, r.llm_calls, r.judge_source]),
      ],
      `${e.name.replace(/[^a-z0-9]+/gi, "_")}.csv`,
    );
  }),

  http.get(u("calibrations/"), async ({ request }) => {
    await latency();
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const at = iso(Date.now() - 4 * 86400_000);
    return json([
      { id: 1, system_key: "edutriage", alpha: 0.05, lambda_hat: 0.71, n: 500, computed_at: at, is_active: false },
      { id: 2, system_key: "edutriage", alpha: 0.1, lambda_hat: 0.62, n: 500, computed_at: at, is_active: true },
      { id: 3, system_key: "edutriage", alpha: 0.15, lambda_hat: 0.55, n: 500, computed_at: at, is_active: false },
    ]);
  }),

  http.post(u("playground/"), async ({ request }) => {
    await latency(150, 300);
    const g = guard(request, RESEARCH);
    if (g.error) return g.error;
    const body = (await request.json()) as { question: string; textbook_id: number; scope_max_chapter: number; system_keys: string[] };
    if (!body.question?.trim()) return apiError(400, "validation_error", "Type a question first.", { question: ["Type a question first."] });
    if (!textbookById(body.textbook_id)) return apiError(400, "validation_error", "Choose a textbook.");
    if (!body.system_keys?.length) return apiError(400, "validation_error", "Choose at least one system.");
    const runs = body.system_keys.map((key) =>
      createRun({ question: body.question.trim(), textbookId: body.textbook_id, scope: body.scope_max_chapter, systemKey: key, userId: g.user.id }),
    );
    save();
    return json({ runs: runs.map((r) => materializeRun(r)) }, 201);
  }),
];
