/**
 * Run creation and lookup. Experiment result rows reference synthetic run IDs
 * ("run-<experiment>-<n>"); those runs are planned on first access so the
 * inspector can open any result.
 */
import { getDb, nextId, retrieve, save } from "./db";
import { planRun, type PlannedRun } from "./pipeline";
import { findExperimentByPrefix, generateResults } from "./experiments";

export function createRun(opts: {
  question: string;
  textbookId: number;
  scope: number;
  systemKey?: string;
  userId: number | null;
}) {
  const db = getDb();
  const sys = db.systems.find((s) => s.key === (opts.systemKey ?? "edutriage"))!;
  const run = planRun({
    question: opts.question,
    textbookId: opts.textbookId,
    scope: opts.scope,
    systemKey: sys.key,
    systemName: sys.name,
    userId: opts.userId,
  });
  run.response_id = nextId("response");
  db.runs.push(run);
  return run;
}

export function resolveRun(id: string): PlannedRun | undefined {
  const db = getDb();
  const existing = db.runs.find((r) => r.id === id);
  if (existing) return existing;
  const m = id.match(/^run-([0-9a-f]{8})-(\d+)$/);
  if (!m) return undefined;
  const exp = findExperimentByPrefix(m[1]);
  if (!exp) return undefined;
  const result = generateResults(exp)[Number(m[2]) - 1];
  if (!result) return undefined;
  const textbookId = guessTextbook(result.question);
  const sys = db.systems.find((s) => s.key === exp.system_key) ?? db.systems[0];
  const savedFree = db.gpuFreeAt;
  const run = planRun({ question: result.question, textbookId, scope: 3, systemKey: sys.key, systemName: sys.name, userId: null });
  db.gpuFreeAt = savedFree;
  const finishedAt = exp.started_at_ms ? exp.started_at_ms + (Number(m[2]) - 1) * exp.ms_per_item : Date.now() - 3600_000;
  run.id = id;
  run.created_ms = finishedAt - run.total_ms - 500;
  run.start_ms = finishedAt - run.total_ms;
  run.model_name = exp.generator_model;
  run.corpus_version = exp.corpus_version;
  run.response_id = nextId("response");
  db.runs.push(run);
  save();
  return run;
}

/** Picks the textbook whose passages best match the question (falls back to Life Science). */
function guessTextbook(question: string): number {
  const db = getDb();
  let best = { id: 1, score: 0 };
  for (const tb of db.textbooks.filter((t) => t.source === "TQA")) {
    const score = retrieve(tb.id, question, null, 1)[0]?.score ?? 0;
    if (score > best.score) best = { id: tb.id, score };
  }
  return best.id;
}
