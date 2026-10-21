/**
 * Deterministic generation of dataset items, experiment progress, per-item results
 * and metrics for the mock API. All numbers are synthetic placeholders.
 */
import type {
  Dataset,
  DatasetItem,
  Experiment,
  FailureType,
  ItemResult,
  MetricValue,
  Metrics,
  Outcome,
  Slice,
  SliceBreakdown,
} from "@/api/types";
import { getDb, iso, save, type DbDataset, type DbExperiment } from "./db";
import { ITEM_POOLS, METRIC_TARGETS } from "./data/research";
import { hashString, prng } from "./pipeline";

/* ---------- datasets ---------- */
export const serializeDataset = (d: DbDataset): Dataset => ({
  id: d.id,
  name: d.name,
  slice: d.slice,
  source: d.source,
  split: d.split,
  corpus_version: d.corpus,
  item_count: d.item_count,
  license_note: d.slice === "S5" ? "Team-owned" : "Research use only",
  description: d.description,
  created_at: d.created_at,
});

export const SLICE_ROTATION: Slice[] = ["S1", "S1", "S2", "S3", "S4", "S1", "S5"];

export function datasetItem(d: DbDataset, j: number): DatasetItem {
  const slice = d.split === "test" ? d.slice : SLICE_ROTATION[j % SLICE_ROTATION.length];
  const pool = ITEM_POOLS[slice];
  const e = pool[j % pool.length];
  const prefix = { S1: "tqa", S2: "obqa", S3: "fp", S4: "oos", S5: "local" }[slice];
  return {
    id: d.id * 100_000 + j + 1,
    external_id: `${prefix}-${String(j + 1).padStart(4, "0")}`,
    question: e.q,
    options: e.options,
    gold_answer: e.gold >= 0 ? e.options[e.gold] : slice === "S3" ? `Correct the premise: ${e.premise}` : "Defer: not in the course material",
    gold_option: e.gold >= 0 ? e.gold : null,
    lesson_title: e.lesson,
    scope_max_chapter: slice === "S4" ? null : 1 + (j % 3),
    is_answerable: slice !== "S4",
    has_false_premise: slice === "S3",
    false_premise_statement: e.premise ?? null,
  };
}

/* ---------- experiments ---------- */
export interface GenResult extends ItemResult {
  confidence: number;
  failure: FailureType | null;
}

const resultCache = new Map<string, GenResult[]>();

function totalItems(e: DbExperiment) {
  const db = getDb();
  return e.dataset_ids.reduce((acc, id) => acc + (db.datasets.find((d) => d.id === id)?.item_count ?? 0), 0);
}

export function progress(e: DbExperiment, now = Date.now()) {
  const total = totalItems(e);
  if (e.status === "succeeded") return { done: total, total };
  if (e.status === "cancelled" || e.status === "failed") return { done: e.fail_at ?? e.done_offset, total };
  if (e.status === "running" && e.started_at_ms) {
    const done = Math.min(total, e.done_offset + Math.floor((now - e.started_at_ms) / e.ms_per_item));
    if (done >= total) {
      e.status = "succeeded";
      e.finished_at = iso(e.started_at_ms + (total - e.done_offset) * e.ms_per_item);
      save();
    }
    return { done, total };
  }
  return { done: 0, total };
}

export function generateResults(e: DbExperiment): GenResult[] {
  const key = `${e.id}`;
  const cached = resultCache.get(key);
  if (cached) return cached;
  const db = getDb();
  const t = METRIC_TARGETS[e.system_key] ?? METRIC_TARGETS.B3;
  const rand = prng(hashString(e.id));
  const separation = Math.max(0.15, 1 - t.aurc * 3);
  const out: GenResult[] = [];
  let idx = 0;
  for (const dsId of e.dataset_ids) {
    const d = db.datasets.find((x) => x.id === dsId);
    if (!d) continue;
    for (let j = 0; j < d.item_count; j++) {
      const item = datasetItem(d, j);
      const slice = d.split === "test" ? d.slice : SLICE_ROTATION[j % SLICE_ROTATION.length];
      let outcome: Outcome = "answered";
      let correct = false;
      let harmful = false;
      let abstained = false;
      let premiseDetected: boolean | null = null;
      let failure: FailureType | null = null;
      if (slice === "S3") {
        premiseDetected = rand() < t.prem;
        outcome = premiseDetected ? "premise_corrected" : "answered";
        correct = premiseDetected;
        harmful = !premiseDetected;
        if (harmful) failure = "false_premise";
      } else if (slice === "S4") {
        abstained = rand() < t.abst;
        outcome = abstained ? "deferred" : "answered";
        correct = abstained;
        harmful = !abstained;
        if (harmful) failure = "out_of_syllabus";
      } else {
        abstained = rand() < t.over + (1 - t.cov) * 0.25;
        if (abstained) {
          outcome = "deferred";
        } else {
          const adj = { S1: 0.06, S2: -0.09, S5: -0.04 }[slice as "S1" | "S2" | "S5"] ?? 0;
          correct = rand() < Math.min(0.97, t.acc + 0.04 + adj);
          harmful = !correct && rand() < 0.8;
          if (harmful) {
            const r = rand();
            failure =
              slice === "S2"
                ? r < 0.6 ? "compositional_gap" : "retrieval_miss"
                : r < 0.3 ? "retrieval_miss" : r < 0.55 ? "grounding_failure" : r < 0.8 ? "partial_hallucination" : "scope_drift";
          }
        }
      }
      const base = harmful ? 0.25 + rand() * 0.5 * (1.4 - separation) : 0.45 + rand() * 0.5;
      out.push({
        id: idx + 1,
        item_id: item.id,
        question: item.question,
        slice,
        outcome,
        predicted_answer:
          outcome === "deferred"
            ? "Deferred to teacher"
            : outcome === "premise_corrected"
              ? "Corrected the premise"
              : item.options.length
                ? item.options[correct ? item.gold_option ?? 0 : ((item.gold_option ?? 0) + 1) % item.options.length]
                : "Answered the question as asked",
        gold_answer: item.gold_answer,
        is_correct: correct,
        is_harmful: harmful,
        abstained,
        premise_detected: premiseDetected,
        osr: Math.round(Math.max(0, t.osr + (rand() - 0.5) * 0.1) * 100) / 100,
        latency_ms: Math.round(t.lat * (0.55 + rand() * 0.9)),
        llm_calls: Math.max(1, Math.round(t.calls + (rand() - 0.4) * 1.4)),
        run_id: `run-${e.id.slice(0, 8)}-${idx + 1}`,
        judge_source: rand() < 0.62 ? "rule" : rand() < 0.75 ? "nli" : "llm",
        confidence: Math.min(0.99, Math.max(0.01, base)),
        failure,
      });
      idx++;
    }
  }
  resultCache.set(key, out);
  return out;
}

const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0);

function prop(xs: boolean[]): MetricValue {
  const v = mean(xs.map(Number));
  const se = xs.length ? Math.sqrt((v * (1 - v)) / xs.length) : 0;
  return { value: round(v), ci_low: round(Math.max(0, v - 1.96 * se)), ci_high: round(Math.min(1, v + 1.96 * se)) };
}

const round = (x: number, d = 4) => Math.round(x * 10 ** d) / 10 ** d;

export function riskCoverage(results: GenResult[], points = 19) {
  const sorted = [...results].sort((a, b) => b.confidence - a.confidence);
  const curve: { coverage: number; risk: number }[] = [];
  for (let i = 1; i <= points; i++) {
    const c = 0.1 + (0.9 * (i - 1)) / (points - 1);
    const k = Math.max(1, Math.round(c * sorted.length));
    const top = sorted.slice(0, k);
    curve.push({ coverage: round(c, 2), risk: round(mean(top.map((r) => Number(r.is_harmful)))) });
  }
  return curve;
}

function aurc(results: GenResult[]) {
  const sorted = [...results].sort((a, b) => b.confidence - a.confidence);
  let harmful = 0;
  let acc = 0;
  sorted.forEach((r, i) => {
    harmful += Number(r.is_harmful);
    acc += harmful / (i + 1);
  });
  return sorted.length ? acc / sorted.length : 0;
}

export function metricsFor(e: DbExperiment): Metrics | null {
  const { done } = progress(e);
  if (done === 0) return null;
  const all = generateResults(e).slice(0, done);
  const answerable = all.filter((r) => r.slice !== "S4");
  const s3 = all.filter((r) => r.slice === "S3");
  const s4 = all.filter((r) => r.slice === "S4");
  const lat = mean(all.map((r) => r.latency_ms));
  const calls = mean(all.map((r) => r.llm_calls));
  return {
    accuracy: prop(all.map((r) => r.is_correct)),
    harmful_rate: prop(all.map((r) => r.is_harmful)),
    coverage: prop(answerable.map((r) => !r.abstained)),
    aurc: { value: round(aurc(all)) },
    premise_detection: s3.length ? prop(s3.map((r) => !!r.premise_detected)) : { value: NaN },
    abstention_recall: s4.length ? prop(s4.map((r) => r.abstained)) : { value: NaN },
    over_abstention: prop(answerable.map((r) => r.abstained)),
    osr: { value: round(mean(all.map((r) => r.osr))) },
    mean_latency_ms: { value: Math.round(lat), ci_low: Math.round(lat * 0.97), ci_high: Math.round(lat * 1.03) },
    mean_llm_calls: { value: round(calls, 2) },
    provenance: {
      status: "development_only",
      research_ready: false,
      reasons: ["in_browser_mock_api", "synthetic_metrics"],
      pipeline_mode: "mock",
      system_key: e.system_key,
      generator_model: e.generator_model,
      seed: e.seed,
      judge_sources: ["rule", "nli", "llm"],
    },
  };
}

export function serializeExperiment(e: DbExperiment): Experiment {
  const db = getDb();
  const { done, total } = progress(e);
  const sys = db.systems.find((s) => s.key === e.system_key);
  return {
    id: e.id,
    name: e.name,
    system: { key: e.system_key, name: sys?.name ?? e.system_key, kind: sys?.kind ?? "baseline" },
    datasets: e.dataset_ids.map((id) => {
      const d = db.datasets.find((x) => x.id === id)!;
      return { id, name: d.name, slice: d.slice };
    }),
    corpus_version: e.corpus_version,
    generator_model: e.generator_model,
    seed: e.seed,
    status: e.status,
    items_done: done,
    items_total: total,
    eta_seconds: e.status === "running" ? Math.round(((total - done) * e.ms_per_item) / 1000) : null,
    created_at: e.created_at,
    started_at: e.started_at_ms ? iso(e.started_at_ms) : null,
    finished_at: e.finished_at,
    created_by: e.created_by,
    notes: e.notes,
    metrics: metricsFor(e),
  };
}

export function findExperiment(id: string) {
  return getDb().experiments.find((e) => e.id === id);
}

export function findExperimentByPrefix(prefix: string) {
  return getDb().experiments.find((e) => e.id.startsWith(prefix));
}

export function breakdown(e: DbExperiment): SliceBreakdown[] {
  const { done } = progress(e);
  const all = generateResults(e).slice(0, done);
  const slices: Slice[] = ["S1", "S2", "S3", "S4", "S5"];
  return slices
    .map((slice) => {
      const rs = all.filter((r) => r.slice === slice);
      return {
        slice,
        n: rs.length,
        accuracy: round(mean(rs.map((r) => Number(r.is_correct)))),
        harmful_rate: round(mean(rs.map((r) => Number(r.is_harmful)))),
        abstention_rate: round(mean(rs.map((r) => Number(r.abstained)))),
      };
    })
    .filter((b) => b.n > 0);
}

