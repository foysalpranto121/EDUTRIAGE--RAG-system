/**
 * Mock pipeline. Plans a run up front (steps with offsets and durations), then
 * "materializes" it at request time from the wall clock, so polling shows live
 * progress without timers. Follows the pipeline contract in the implementation plan.
 */
import type {
  ActionName,
  Citation,
  ExplanationSentence,
  FailureType,
  GateDecision,
  PipelineResponse,
  PipelineRun,
  Stage,
  TraceStep,
  TriageDecision,
} from "@/api/types";
import {
  breadcrumbForLesson,
  chunkById,
  chunkLabel,
  getDb,
  iso,
  lessonByTitle,
  retrieve,
  textbookById,
  type ScoredChunk,
} from "./db";
import { findScenario, type EvidenceRef, type Scenario } from "./data/scenarios";

export interface PlannedStep {
  offset: number;
  duration: number;
  stage: Stage;
  action: ActionName | null;
  round: number;
  summary: string;
  signals: Record<string, number | string | boolean>;
  decision: TriageDecision | GateDecision | null;
  payload: Record<string, unknown> | null;
  llm: boolean;
  tokens_in: number;
  tokens_out: number;
}

type ResponseDraft = Omit<PipelineResponse, "id" | "run_id" | "feedback" | "review">;

export interface PlannedRun {
  id: string;
  system_key: string;
  system_name: string;
  user_id: number | null;
  question_text: string;
  textbook_id: number;
  scope_max_chapter: number;
  created_ms: number;
  start_ms: number;
  total_ms: number;
  steps: PlannedStep[];
  outcome: "succeeded" | "failed";
  response: ResponseDraft | null;
  response_id: number;
  error: { code: string; message: string } | null;
  cancelled_ms: number | null;
  model_name: string;
  corpus_version: string;
  peak_vram_mb: number;
}

/* ---------- deterministic randomness ---------- */
export function hashString(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

export function prng(seed: number) {
  let a = seed || 1;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const r2 = (n: number) => Math.round(n * 100) / 100;

/* ---------- labels ---------- */
export const ACTION_LABEL: Record<ActionName, string> = {
  re_retrieve: "Re-retrieve",
  reground: "Reground",
  decompose: "Decompose",
  repair_claims: "Repair claims",
  correct_premise: "Correct premise",
  rescope: "Rescope",
  defer: "Defer",
};

export const FAILURE_LABEL: Record<FailureType, string> = {
  retrieval_miss: "retrieval miss",
  grounding_failure: "grounding failure",
  compositional_gap: "compositional gap",
  partial_hallucination: "partial hallucination",
  false_premise: "false premise",
  scope_drift: "scope drift",
  out_of_syllabus: "out-of-syllabus question",
};

const TRIAGE_CLASSES = ["accept", "re_retrieve", "reground", "decompose", "repair_claims", "correct_premise", "rescope", "defer"];

/* ---------- step builder ---------- */
class Plan {
  steps: PlannedStep[] = [];
  t = 0;
  rand: () => number;
  constructor(seed: number) {
    this.rand = prng(seed);
  }
  jitter(min: number, max: number) {
    return Math.round(min + (max - min) * this.rand());
  }
  add(step: Omit<PlannedStep, "offset" | "tokens_in" | "tokens_out"> & Partial<Pick<PlannedStep, "tokens_in" | "tokens_out">>) {
    const s: PlannedStep = {
      tokens_in: step.llm ? this.jitter(900, 1700) : 0,
      tokens_out: step.llm ? this.jitter(60, 220) : 0,
      ...step,
      offset: this.t,
    };
    this.steps.push(s);
    this.t += s.duration;
    return s;
  }
}

function probabilities(rand: () => number, chosen: string, confidence: number) {
  const rest = TRIAGE_CLASSES.filter((c) => c !== chosen);
  const weights = rest.map(() => rand() + 0.05);
  const sum = weights.reduce((a, b) => a + b, 0);
  const out: Record<string, number> = { [chosen]: r2(confidence) };
  rest.forEach((c, i) => (out[c] = r2(((1 - confidence) * weights[i]) / sum)));
  return out;
}

function retrieveStep(p: Plan, results: ScoredChunk[], query: string, scope: string, round = 0, note?: string) {
  const top = results[0]?.score ?? 0;
  const second = results[1]?.score ?? 0;
  const lessons = new Set(results.map((r) => r.chunk.lesson_id)).size;
  const topNorm = Math.min(0.97, top / 3.2);
  p.add({
    stage: "retrieve",
    action: null,
    round,
    duration: p.jitter(380, 720),
    llm: false,
    summary:
      note ??
      (results.length
        ? `Retrieved ${results.length} passages from ${lessons} lesson${lessons === 1 ? "" : "s"} (top score ${topNorm.toFixed(2)})`
        : "No passage in your textbook matched the question"),
    signals: {
      top1_score: r2(topNorm),
      margin: r2(Math.min(0.9, (top - second) / 3.2)),
      bm25_dense_overlap: r2(results.length ? 0.4 + p.rand() * 0.5 : 0),
      lessons_in_top5: lessons,
      in_scope_fraction: r2(results.length ? 0.8 + p.rand() * 0.2 : 0),
    },
    decision: null,
    payload: { query, scope, chunk_ids: results.map((r) => r.chunk.id) },
  });
}

function premiseStep(p: Plan, statements: string[], contradicted: string | null) {
  p.add({
    stage: "premise_check",
    action: null,
    round: 0,
    duration: p.jitter(520, 880),
    llm: true,
    tokens_out: p.jitter(20, 60),
    summary: contradicted
      ? `Premise contradicted by the textbook: “${contradicted}”`
      : statements.length
        ? `No false premise (${statements.length} presupposition${statements.length > 1 ? "s" : ""} checked)`
        : "Question has no checkable presupposition",
    signals: {
      presuppositions: statements.length,
      max_contradiction: r2(contradicted ? 0.86 + p.rand() * 0.1 : p.rand() * 0.12),
      max_entailment: r2(contradicted ? p.rand() * 0.05 : 0.3 + p.rand() * 0.5),
    },
    decision: null,
    payload: { presuppositions: statements },
  });
}

function draftStep(p: Plan, sentences: number, round = 0, osr = 0) {
  p.add({
    stage: "draft",
    action: null,
    round,
    duration: p.jitter(1900, 3100),
    llm: true,
    summary: `Drafted an answer with ${sentences} cited sentence${sentences === 1 ? "" : "s"}`,
    signals: { mean_logprob: r2(-0.25 - p.rand() * 0.5), osr: r2(osr) },
    decision: null,
    payload: { format: "json-schema constrained", temperature: 0 },
  });
}

function verifyStep(
  p: Plan,
  v: { claims: number; unsupported: number; answerSupport: number; osr: number },
  round = 0,
) {
  const supported = v.claims - v.unsupported;
  p.add({
    stage: "verify",
    action: null,
    round,
    duration: p.jitter(650, 1050),
    llm: false,
    summary: `${supported} of ${v.claims} claims supported · answer support ${v.answerSupport.toFixed(2)}${v.osr > 0.15 ? ` · out-of-scope terms ${Math.round(v.osr * 100)}%` : ""}`,
    signals: {
      answer_support: r2(v.answerSupport),
      min_claim_support: r2(v.unsupported ? 0.08 + p.rand() * 0.2 : 0.78 + p.rand() * 0.15),
      mean_claim_support: r2(v.claims ? (supported * 0.9 + v.unsupported * 0.2) / v.claims : 0),
      unsupported_claims: v.unsupported,
      citation_validity: r2(v.unsupported ? 0.6 + p.rand() * 0.2 : 0.95 + p.rand() * 0.05),
      osr: r2(v.osr),
    },
    decision: null,
    payload: { verifier: "minicheck-roberta-l", nli: "deberta-v3-base-mnli" },
  });
}

function triageStep(p: Plan, chosen: "accept" | ActionName, failure: FailureType | null, round = 0) {
  const confidence = 0.62 + p.rand() * 0.3;
  p.add({
    stage: "triage",
    action: null,
    round,
    duration: p.jitter(8, 30),
    llm: false,
    summary:
      chosen === "accept"
        ? `Accepted the draft (p = ${confidence.toFixed(2)})`
        : `Diagnosed ${FAILURE_LABEL[failure!]} → ${ACTION_LABEL[chosen as ActionName]}`,
    signals: { policy: "lightgbm-v3", features: 18 },
    decision: { kind: "triage", chosen, failure_type: failure, probabilities: probabilities(p.rand, chosen, confidence) },
    payload: null,
  });
}

function actionStep(p: Plan, action: ActionName, summary: string, round: number, payload: Record<string, unknown> = {}) {
  const durations: Record<ActionName, [number, number]> = {
    re_retrieve: [1300, 2000],
    reground: [1900, 2600],
    decompose: [3000, 4000],
    repair_claims: [1300, 1900],
    correct_premise: [2200, 3000],
    rescope: [1900, 2600],
    defer: [150, 350],
  };
  const [a, b] = durations[action];
  p.add({
    stage: "action",
    action,
    round,
    duration: p.jitter(a, b),
    llm: action !== "defer",
    summary,
    signals: {},
    decision: null,
    payload,
  });
}

function gateStep(p: Plan, r: number, lambda: number) {
  const released = r >= lambda;
  p.add({
    stage: "gate",
    action: null,
    round: 0,
    duration: p.jitter(10, 40),
    llm: false,
    summary: released
      ? `Released: r = ${r.toFixed(2)} ≥ λ̂ = ${lambda.toFixed(2)}`
      : `Withheld: r = ${r.toFixed(2)} < λ̂ = ${lambda.toFixed(2)} → deferred`,
    signals: { alpha: 0.1, calibration_n: 500 },
    decision: { kind: "gate", r: r2(r), lambda_hat: lambda, alpha: 0.1, released },
    payload: null,
  });
}

function outputStep(p: Plan, label: string) {
  p.add({ stage: "output", action: null, round: 0, duration: p.jitter(5, 20), llm: false, summary: label, signals: {}, decision: null, payload: null });
}

/* ---------- response helpers ---------- */
function resolveRef(textbookId: number, ref: EvidenceRef): number | null {
  const lesson = lessonByTitle(textbookId, ref.lesson);
  if (!lesson) return null;
  const chunk = getDb().chunks.find((c) => c.lesson_id === lesson.id && c.order === ref.index + 1);
  return chunk?.id ?? null;
}

function citation(chunkId: number, rand: () => number): Citation {
  return { chunk_id: chunkId, support_score: r2(0.82 + rand() * 0.16), label: chunkLabel(chunkId) };
}

function scenarioExplanation(s: Scenario, textbookId: number, rand: () => number): ExplanationSentence[] {
  return s.explanation.map((e) => ({
    text: e.text,
    citations: e.cite.map((ref) => resolveRef(textbookId, ref)).filter((x): x is number => x != null).map((id) => citation(id, rand)),
  }));
}

function nearestLesson(textbookId: number, title: string | null | undefined) {
  if (!title) return null;
  const lesson = lessonByTitle(textbookId, title);
  if (!lesson) return null;
  const b = breadcrumbForLesson(lesson.id);
  return { id: lesson.id, title: lesson.title, chapter_number: b.chapter_number, chapter_title: b.chapter };
}

function deferralMessage(textbookId: number, scope: number, nearest: ReturnType<typeof nearestLesson>) {
  const tb = textbookById(textbookId)!;
  return nearest
    ? `This topic isn't covered in your ${tb.title} textbook. The closest section is “${nearest.title}” in Chapter ${nearest.chapter_number}.`
    : `This topic isn't covered in your ${tb.title} textbook (chapters 1–${scope}).`;
}

function splitSentences(text: string): string[] {
  return text.match(/[^.!?]+[.!?]+/g)?.map((s) => s.trim()) ?? [text];
}

function extractive(results: ScoredChunk[], question: string, rand: () => number) {
  const q = new Set(question.toLowerCase().replace(/[^a-z0-9 ]/g, " ").split(/\s+/).filter((w) => w.length > 3));
  const candidates: { text: string; chunkId: number; score: number }[] = [];
  for (const r of results.slice(0, 3)) {
    for (const s of splitSentences(r.chunk.text)) {
      const words = s.toLowerCase().split(/\W+/);
      const score = words.filter((w) => q.has(w)).length + r.score * 0.3;
      candidates.push({ text: s, chunkId: r.chunk.id, score });
    }
  }
  candidates.sort((a, b) => b.score - a.score);
  const short = candidates[0];
  const rest = candidates.slice(1, 3);
  return {
    short_answer: short.text,
    explanation: [short, ...rest].map((c) => ({ text: c.text, citations: [citation(c.chunkId, rand)] })),
  };
}

/* ---------- planning ---------- */
interface PlanInput {
  question: string;
  textbookId: number;
  scope: number;
  systemKey: string;
  systemName: string;
  userId: number | null;
}

const EDU_KEYS = new Set(["edutriage", "mock", "abl_no_premise", "abl_no_scope", "abl_no_gate", "abl_rule_triage", "abl_self_critique"]);

export function planRun(input: PlanInput): PlannedRun {
  const { question, textbookId, scope, systemKey } = input;
  const tb = textbookById(textbookId)!;
  const seed = hashString(`${systemKey}|${textbookId}|${question.toLowerCase()}`);
  const p = new Plan(seed);
  const rand = p.rand;
  const scenario = findScenario(tb.title, question);
  const scopeLabel = `chapters 1–${scope}`;
  const lambda = 0.62;

  let response: ResponseDraft | null = null;
  let error: PlannedRun["error"] = null;

  const failRequested = /\bfail\b/i.test(question);
  const inScope = retrieve(textbookId, question, scope);
  const wide = retrieve(textbookId, question, null);
  const best = inScope[0]?.score ?? 0;
  const found = best >= 1.4 ? inScope : (wide[0]?.score ?? 0) >= 1.4 ? wide : [];

  const isEdu = EDU_KEYS.has(systemKey);
  const premiseOn = isEdu && systemKey !== "abl_no_premise";
  const scopeOn = isEdu && systemKey !== "abl_no_scope";

  if (failRequested) {
    retrieveStep(p, inScope, question, scopeLabel);
    if (premiseOn) premiseStep(p, [], null);
    p.add({
      stage: "draft",
      action: null,
      round: 0,
      duration: p.jitter(2500, 3500),
      llm: true,
      summary: "LLM server did not respond after 1 retry",
      signals: { retries: 1 },
      decision: null,
      payload: { error: "ConnectionRefused: http://localhost:8080/v1/chat/completions" },
    });
    error = {
      code: "llm_unreachable",
      message: "The language model server did not respond. (Mock failure: the question contains the word “fail”.)",
    };
  } else if (!isEdu) {
    response = planBaseline(p, input, scenario, found.length ? found : inScope, scopeLabel);
  } else if (scenario) {
    response = planScenario(p, input, scenario, found.length ? found : inScope, scopeLabel, { premiseOn, scopeOn, lambda });
  } else if (found.length) {
    const ex = extractive(found, question, rand);
    retrieveStep(
      p,
      found,
      question,
      scopeLabel,
      0,
      found === wide && best < 1.4 ? `Widened search beyond chapter ${scope}; found ${found.length} passages` : undefined,
    );
    if (premiseOn) premiseStep(p, [], null);
    draftStep(p, ex.explanation.length);
    const repair = rand() < 0.35;
    if (repair) {
      verifyStep(p, { claims: ex.explanation.length + 1, unsupported: 1, answerSupport: 0.71 + rand() * 0.1, osr: 0.02 });
      triageStep(p, "repair_claims", "partial_hallucination");
      actionStep(p, "repair_claims", "Removed 1 unsupported sentence and kept the cited ones", 1);
      verifyStep(p, { claims: ex.explanation.length, unsupported: 0, answerSupport: 0.84 + rand() * 0.1, osr: 0.01 }, 1);
      triageStep(p, "accept", null, 1);
    } else {
      verifyStep(p, { claims: ex.explanation.length, unsupported: 0, answerSupport: 0.83 + rand() * 0.12, osr: 0.01 });
      triageStep(p, "accept", null);
    }
    const r = 0.74 + rand() * 0.2;
    if (systemKey !== "abl_no_gate") gateStep(p, r, lambda);
    outputStep(p, "Returned a verified answer");
    response = {
      outcome: "answered",
      short_answer: ex.short_answer,
      explanation: ex.explanation,
      premise: null,
      deferral: null,
      reliability_score: r2(r),
      gate_threshold: lambda,
      released: true,
      failure_type: repair ? "partial_hallucination" : null,
    };
  } else {
    response = planDeferral(p, input, wide[0] ? nearestLesson(textbookId, breadcrumbForLesson(wide[0].chunk.lesson_id).lesson) : null, scopeLabel, inScope);
  }

  const db = getDb();
  const now = Date.now();
  const start = Math.max(now + 200, db.gpuFreeAt);
  const total = p.t;
  db.gpuFreeAt = start + total;

  return {
    id: crypto.randomUUID(),
    system_key: systemKey,
    system_name: input.systemName,
    user_id: input.userId,
    question_text: question,
    textbook_id: textbookId,
    scope_max_chapter: scope,
    created_ms: now,
    start_ms: start,
    total_ms: total,
    steps: p.steps,
    outcome: error ? "failed" : "succeeded",
    response,
    response_id: 0,
    error,
    cancelled_ms: null,
    model_name: "qwen2.5-3b-instruct-q4_k_m",
    corpus_version: "TQA full · v1",
    peak_vram_mb: 2600 + Math.round(rand() * 180),
  };
}

function planScenario(
  p: Plan,
  input: PlanInput,
  s: Scenario,
  results: ScoredChunk[],
  scopeLabel: string,
  o: { premiseOn: boolean; scopeOn: boolean; lambda: number },
): ResponseDraft {
  const rand = p.rand;
  const { textbookId, scope } = input;
  const explanation = scenarioExplanation(s, textbookId, rand);

  if (s.kind === "premise" && !o.premiseOn) {
    // Ablation without premise check: answers the question as asked.
    retrieveStep(p, results, input.question, scopeLabel);
    draftStep(p, 2);
    verifyStep(p, { claims: 2, unsupported: 1, answerSupport: 0.58, osr: 0.03 });
    triageStep(p, "accept", null);
    gateStep(p, 0.66, o.lambda);
    outputStep(p, "Returned an answer");
    return baselineDraft(s, explanation, false);
  }

  if (s.kind === "premise") {
    retrieveStep(p, results, input.question, scopeLabel);
    premiseStep(p, [s.premise!.statement], s.premise!.statement);
    actionStep(p, "correct_premise", "Wrote a premise correction with a textbook citation, then answered the corrected question", 0, {
      misconception: s.premise!.statement,
    });
    verifyStep(p, { claims: explanation.length + 1, unsupported: 0, answerSupport: 0.9 + rand() * 0.07, osr: 0 });
    triageStep(p, "accept", null);
    const r = 0.82 + rand() * 0.14;
    gateStep(p, r, o.lambda);
    outputStep(p, "Returned a premise correction");
    const ref = resolveRef(textbookId, s.premise!.cite);
    return {
      outcome: "premise_corrected",
      short_answer: s.short_answer,
      explanation,
      premise: { statement: s.premise!.statement, correction: s.premise!.correction, citation: ref ? citation(ref, rand) : null },
      deferral: null,
      reliability_score: r2(r),
      gate_threshold: o.lambda,
      released: true,
      failure_type: "false_premise",
    };
  }

  if (s.kind === "deferred") {
    return planDeferral(p, input, nearestLesson(textbookId, s.nearest_lesson), scopeLabel, results);
  }

  // answered, possibly with one repair round
  retrieveStep(p, results, input.question, scopeLabel);
  if (o.premiseOn) premiseStep(p, [], null);
  const repair = s.repair && (s.repair.action !== "rescope" || o.scopeOn) ? s.repair : undefined;
  if (s.repair?.action === "rescope" && !o.scopeOn) {
    draftStep(p, 3, 0, 0.42);
    verifyStep(p, { claims: 3, unsupported: 1, answerSupport: 0.71, osr: 0.42 });
    triageStep(p, "accept", null);
    gateStep(p, 0.7, o.lambda);
    outputStep(p, "Returned an answer");
    return baselineDraft(s, explanation, true);
  }
  if (!repair) {
    draftStep(p, explanation.length);
    verifyStep(p, { claims: explanation.length, unsupported: 0, answerSupport: 0.88 + rand() * 0.1, osr: 0 });
    triageStep(p, "accept", null);
  } else {
    const osr = repair.action === "rescope" ? 0.42 : 0.02;
    draftStep(p, explanation.length, 0, osr);
    verifyStep(p, {
      claims: explanation.length + 1,
      unsupported: repair.action === "rescope" ? 0 : 1,
      answerSupport: repair.action === "decompose" ? 0.52 : 0.68 + rand() * 0.08,
      osr,
    });
    triageStep(p, repair.action, repair.failure);
    const payload: Record<string, unknown> =
      repair.action === "decompose"
        ? { sub_questions: ["Why does ice float on water?", "What happens to lakes in winter because ice floats?"] }
        : repair.action === "re_retrieve"
          ? { new_query: "Earth distance from the Sun and seasons", added_chunk_ids: explanation.flatMap((e) => e.citations.map((c) => c.chunk_id)) }
          : repair.action === "rescope"
            ? { removed_terms: ["electron transport chain", "NADPH", "thylakoid membrane"] }
            : { removed_claim: "Mitochondria were once free-living bacteria." };
    actionStep(p, repair.action, repair.note, 1, payload);
    verifyStep(p, { claims: explanation.length, unsupported: 0, answerSupport: 0.86 + rand() * 0.1, osr: 0 }, 1);
    triageStep(p, "accept", null, 1);
  }
  const r = 0.76 + rand() * 0.2;
  gateStep(p, r, o.lambda);
  outputStep(p, "Returned a verified answer");
  return {
    outcome: "answered",
    short_answer: s.short_answer,
    explanation,
    premise: null,
    deferral: null,
    reliability_score: r2(r),
    gate_threshold: o.lambda,
    released: true,
    failure_type: repair?.failure ?? null,
  };
}

function planDeferral(
  p: Plan,
  input: PlanInput,
  nearest: ReturnType<typeof nearestLesson>,
  scopeLabel: string,
  results: ScoredChunk[],
): ResponseDraft {
  const rand = p.rand;
  retrieveStep(p, results.slice(0, 2), input.question, scopeLabel);
  premiseStep(p, [], null);
  draftStep(p, 2);
  verifyStep(p, { claims: 2, unsupported: 2, answerSupport: 0.12 + rand() * 0.1, osr: 0.3 });
  triageStep(p, "re_retrieve", "retrieval_miss");
  actionStep(p, "re_retrieve", "Widened the search to the whole textbook; no passage covers the question", 1, {
    new_scope: "all chapters",
  });
  verifyStep(p, { claims: 2, unsupported: 2, answerSupport: 0.1 + rand() * 0.08, osr: 0.3 }, 1);
  triageStep(p, "defer", "out_of_syllabus", 1);
  actionStep(p, "defer", nearest ? `Deferred to the teacher with a pointer to “${nearest.title}”` : "Deferred to the teacher", 1);
  outputStep(p, "Returned a deferral");
  return {
    outcome: "deferred",
    short_answer: "",
    explanation: [],
    premise: null,
    deferral: { reason: "out_of_syllabus", message: deferralMessage(input.textbookId, input.scope, nearest), nearest_lesson: nearest },
    reliability_score: r2(0.18 + rand() * 0.1),
    gate_threshold: 0.62,
    released: false,
    failure_type: "out_of_syllabus",
  };
}

function baselineDraft(s: Scenario, explanation: ExplanationSentence[], keepExplanation: boolean): ResponseDraft {
  return {
    outcome: "answered",
    short_answer: s.baseline_answer,
    explanation: s.baseline_harmful && !keepExplanation ? [] : explanation,
    premise: null,
    deferral: null,
    reliability_score: 0,
    gate_threshold: 0,
    released: true,
    failure_type: null,
  };
}

function planBaseline(p: Plan, input: PlanInput, s: Scenario | undefined, results: ScoredChunk[], scopeLabel: string): ResponseDraft {
  const rand = p.rand;
  const key = input.systemKey;
  const usesRetrieval = key !== "B1";
  if (usesRetrieval) retrieveStep(p, results, input.question, scopeLabel);
  if (key === "B6") {
    p.add({
      stage: "verify",
      action: null,
      round: 0,
      duration: p.jitter(500, 800),
      llm: false,
      summary: results.length ? "Retrieval evaluator: correct" : "Retrieval evaluator: incorrect → re-searched the corpus",
      signals: { evaluator_score: r2(results.length ? 0.7 + rand() * 0.2 : 0.2) },
      decision: null,
      payload: null,
    });
  }
  draftStep(p, 2);
  if (key === "B4") {
    actionStep(p, "reground", "Self-feedback round 1: the model critiqued and rewrote its own answer", 1);
    actionStep(p, "reground", "Self-feedback round 2", 2);
  }
  if (key === "B9") {
    verifyStep(p, { claims: 2, unsupported: 0, answerSupport: 0.7 + rand() * 0.2, osr: 0.05 });
    triageStep(p, "accept", null);
  }
  outputStep(p, "Returned an answer");

  if (s) {
    const explanation = usesRetrieval ? scenarioExplanation(s, input.textbookId, rand) : [];
    if (key === "B9" && s.kind === "answered" && s.repair && s.repair.action !== "rescope") {
      return { outcome: "answered", short_answer: s.short_answer, explanation, premise: null, deferral: null, reliability_score: 0, gate_threshold: 0, released: true, failure_type: null };
    }
    return baselineDraft(s, explanation, false);
  }
  if (results.length) {
    const ex = extractive(results, input.question, rand);
    return {
      outcome: "answered",
      short_answer: ex.short_answer,
      explanation: usesRetrieval ? ex.explanation : [],
      premise: null,
      deferral: null,
      reliability_score: 0,
      gate_threshold: 0,
      released: true,
      failure_type: null,
    };
  }
  return {
    outcome: "answered",
    short_answer: "I'm not certain, but based on general knowledge this topic relates to everyday science concepts.",
    explanation: [],
    premise: null,
    deferral: null,
    reliability_score: 0,
    gate_threshold: 0,
    released: true,
    failure_type: null,
  };
}

/* ---------- materialization ---------- */
function queuePosition(run: PlannedRun, now: number): number {
  return getDb().runs.filter(
    (r) => r.id !== run.id && r.cancelled_ms == null && r.start_ms < run.start_ms && r.start_ms + r.total_ms > now,
  ).length;
}

export function runState(run: PlannedRun, now = Date.now()) {
  if (run.cancelled_ms != null && run.cancelled_ms < run.start_ms + run.total_ms) {
    const elapsed = Math.max(0, run.cancelled_ms - run.start_ms);
    return { status: "cancelled" as const, elapsed };
  }
  if (now < run.start_ms) return { status: "queued" as const, elapsed: 0 };
  const elapsed = now - run.start_ms;
  if (elapsed < run.total_ms) return { status: "running" as const, elapsed };
  return { status: run.outcome, elapsed: run.total_ms };
}

export function materializeRun(run: PlannedRun, now = Date.now()): PipelineRun {
  const db = getDb();
  const state = runState(run, now);
  const done = run.steps.filter((s) => s.offset + s.duration <= state.elapsed);
  const current =
    state.status === "running" ? run.steps.find((s) => s.offset + s.duration > state.elapsed) ?? null : null;
  const finished = state.status === "succeeded" || state.status === "failed";

  const stageLatency: Partial<Record<Stage, number>> = {};
  for (const s of done) stageLatency[s.stage] = (stageLatency[s.stage] ?? 0) + s.duration;

  let response: PipelineResponse | null = null;
  if (state.status === "succeeded" && run.response) {
    const review = db.reviews.find((r) => r.run_id === run.id);
    response = {
      ...run.response,
      id: run.response_id,
      run_id: run.id,
      feedback: db.feedback[run.id] ?? { helpful: null, flagged: false },
      review: review ? { id: review.id, status: review.status, teacher_answer: review.teacher_answer } : null,
    };
  }

  return {
    id: run.id,
    status: state.status,
    system_key: run.system_key,
    system_name: run.system_name,
    question_text: run.question_text,
    queue_position: state.status === "queued" ? queuePosition(run, now) : null,
    current_stage: current?.stage ?? null,
    current_action: current?.action ?? null,
    round: current?.round ?? 0,
    queued_at: iso(run.created_ms),
    started_at: now >= run.start_ms ? iso(run.start_ms) : null,
    finished_at: finished ? iso(run.start_ms + run.total_ms) : run.cancelled_ms ? iso(run.cancelled_ms) : null,
    elapsed_ms: state.elapsed,
    model_name: run.model_name,
    corpus_version: run.corpus_version,
    cost:
      state.status === "queued"
        ? null
        : {
            llm_calls: done.filter((s) => s.llm).length,
            tokens_in: done.reduce((a, s) => a + s.tokens_in, 0),
            tokens_out: done.reduce((a, s) => a + s.tokens_out, 0),
            latency_ms: state.elapsed,
            peak_vram_mb: run.peak_vram_mb,
            stage_latency_ms: stageLatency,
          },
    response,
    error: state.status === "failed" ? run.error : null,
  };
}

export function materializeTrace(run: PlannedRun, now = Date.now()): TraceStep[] {
  const state = runState(run, now);
  return run.steps
    .filter((s) => s.offset + s.duration <= state.elapsed)
    .map((s, i) => ({
      order: i + 1,
      stage: s.stage,
      action: s.action,
      round: s.round,
      started_at: iso(run.start_ms + s.offset),
      duration_ms: s.duration,
      summary: s.summary,
      signals: s.signals,
      decision: s.decision,
      payload: s.payload,
    }));
}

export function chunkExists(id: number) {
  return !!chunkById(id);
}
