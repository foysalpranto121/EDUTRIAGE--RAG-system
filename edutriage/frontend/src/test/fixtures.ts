import type { Citation, PipelineResponse, PipelineRun } from "@/api/types";

export const CHUNK_ID = 11;

export const CITATION: Citation = {
  chunk_id: CHUNK_ID,
  support_score: 0.82,
  label: "Ch 2 · The Moon",
};

export function makeResponse(overrides: Partial<PipelineResponse> = {}): PipelineResponse {
  return {
    id: 501,
    run_id: "run-1",
    outcome: "answered",
    short_answer: "The Moon does not make its own light.",
    explanation: [
      { text: "It reflects light from the Sun.", citations: [CITATION] },
    ],
    premise: null,
    deferral: null,
    reliability_score: 0.86,
    gate_threshold: 0.6,
    released: true,
    failure_type: null,
    feedback: { helpful: null, flagged: false },
    review: null,
    ...overrides,
  };
}

export function makeRun(overrides: Partial<PipelineRun> = {}): PipelineRun {
  return {
    id: "run-1",
    status: "succeeded",
    system_key: "edutriage",
    system_name: "EduTriage",
    question_text: "Why is the Moon bright?",
    queue_position: null,
    current_stage: null,
    current_action: null,
    round: 1,
    queued_at: "2026-10-20T09:00:00Z",
    started_at: "2026-10-20T09:00:01Z",
    finished_at: "2026-10-20T09:00:04Z",
    elapsed_ms: 3200,
    model_name: "mock",
    corpus_version: "TQA full · v1",
    cost: {
      llm_calls: 3,
      tokens_in: 120,
      tokens_out: 60,
      latency_ms: 3200,
      peak_vram_mb: 0,
      stage_latency_ms: {},
    },
    response: makeResponse(),
    error: null,
    ...overrides,
  };
}
