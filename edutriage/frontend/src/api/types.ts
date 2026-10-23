/**
 * API types. These mirror the pipeline contract (implementation plan §6) and the
 * data model (§7.2). When the Django backend exists, replace this file with types
 * generated from its OpenAPI schema (openapi-typescript).
 */

/* ---------- common ---------- */
export type Role = "student" | "teacher" | "researcher" | "annotator" | "admin";

export interface User {
  id: number;
  email: string;
  display_name: string;
  role: Role;
  grade_level: number | null;
  institution: string | null;
}

export interface TokenPair {
  access: string;
  refresh: string;
}

export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface ApiErrorBody {
  code: string;
  message: string;
  field_errors?: Record<string, string[]>;
}

/* ---------- curriculum ---------- */
export type TextbookStatus = "uploaded" | "processing" | "ready" | "failed";
export type TextbookSource = "TQA" | "OpenBookQA" | "SciQ" | "local";

export interface Textbook {
  id: number;
  title: string;
  subject: string;
  grade_level: number | null;
  source: TextbookSource;
  license_note: string;
  status: TextbookStatus;
  chapter_count: number;
  lesson_count: number;
  chunk_count: number;
  created_at: string;
  created_by: string;
  ingestion_job_id: number | null;
}

export interface LessonSummary {
  id: number;
  title: string;
  order: number;
  chunk_count: number;
}

export interface Chapter {
  id: number;
  number: number;
  title: string;
  lessons: LessonSummary[];
}

export interface TextbookStructure {
  textbook: Textbook;
  chapters: Chapter[];
}

export interface Breadcrumb {
  textbook_id: number;
  textbook: string;
  chapter_number: number;
  chapter: string;
  lesson_id: number;
  lesson: string;
}

export interface Chunk {
  id: number;
  lesson_id: number;
  order: number;
  text: string;
  word_count: number;
  breadcrumb: Breadcrumb;
}

export interface LessonDetail {
  id: number;
  title: string;
  breadcrumb: Breadcrumb;
  chunks: Chunk[];
}

export interface GlossaryTerm {
  id: number;
  term: string;
  definition: string;
  lesson_title: string | null;
}

export type JobStatus = "queued" | "running" | "succeeded" | "failed";

export interface IngestionJob {
  id: number;
  textbook_id: number;
  status: JobStatus;
  progress: number;
  log: string[];
  started_at: string | null;
  finished_at: string | null;
}

export type CorpusStatus = "draft" | "building" | "ready" | "failed";

export interface CorpusVersion {
  id: number;
  name: string;
  textbooks: { id: number; title: string }[];
  held_out_lesson_ids: number[];
  status: CorpusStatus;
  build_progress: number;
  built_at: string | null;
  created_at: string;
  embedding_model: string;
  chunk_size_words: number;
  chunk_count: number;
}

/* ---------- pipeline contract ---------- */
export type Outcome = "answered" | "premise_corrected" | "deferred";
export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";
export type Stage = "retrieve" | "premise_check" | "draft" | "verify" | "triage" | "action" | "gate" | "output";
export type ActionName =
  | "re_retrieve"
  | "reground"
  | "decompose"
  | "repair_claims"
  | "correct_premise"
  | "rescope"
  | "defer";
export type FailureType =
  | "retrieval_miss"
  | "grounding_failure"
  | "compositional_gap"
  | "partial_hallucination"
  | "false_premise"
  | "scope_drift"
  | "out_of_syllabus";
export type DeferralReason = "out_of_syllabus" | "low_reliability" | "budget_exhausted";

export interface Citation {
  chunk_id: number;
  support_score: number;
  label: string;
}

export interface ExplanationSentence {
  text: string;
  citations: Citation[];
}

export interface NearestLesson {
  id: number;
  title: string;
  chapter_number: number;
  chapter_title: string;
}

export interface PipelineResponse {
  id: number;
  run_id: string;
  outcome: Outcome;
  short_answer: string;
  explanation: ExplanationSentence[];
  premise: { statement: string; correction: string; citation: Citation | null } | null;
  deferral: { reason: DeferralReason; message: string; nearest_lesson: NearestLesson | null } | null;
  reliability_score: number;
  gate_threshold: number;
  released: boolean;
  failure_type: FailureType | null;
  feedback: { helpful: boolean | null; flagged: boolean };
  review: { id: number; status: ReviewStatus; teacher_answer: string | null } | null;
}

export interface RunCost {
  llm_calls: number;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  peak_vram_mb: number;
  stage_latency_ms: Partial<Record<Stage, number>>;
}

export interface PipelineRun {
  id: string;
  status: RunStatus;
  system_key: string;
  system_name: string;
  question_text: string;
  queue_position: number | null;
  current_stage: Stage | null;
  current_action: ActionName | null;
  round: number;
  queued_at: string;
  started_at: string | null;
  finished_at: string | null;
  elapsed_ms: number;
  model_name: string;
  corpus_version: string;
  cost: RunCost | null;
  response: PipelineResponse | null;
  error: { code: string; message: string } | null;
}

export interface TriageDecision {
  kind: "triage";
  chosen: "accept" | ActionName;
  failure_type: FailureType | null;
  probabilities: Record<string, number>;
}

export interface GateDecision {
  kind: "gate";
  r: number;
  lambda_hat: number;
  alpha: number;
  released: boolean;
}

export interface TraceStep {
  order: number;
  stage: Stage;
  action: ActionName | null;
  round: number;
  started_at: string;
  duration_ms: number;
  summary: string;
  signals: Record<string, number | string | boolean>;
  decision: TriageDecision | GateDecision | null;
  payload: Record<string, unknown> | null;
}

export interface Trace {
  run_id: string;
  steps: TraceStep[];
}

/* ---------- tutor ---------- */
export interface Question {
  id: number;
  text: string;
  created_at: string;
  run: PipelineRun;
}

export interface Conversation {
  id: number;
  textbook: { id: number; title: string };
  scope_max_chapter: { number: number; title: string };
  created_at: string;
  updated_at: string;
  question_count: number;
  last_question: string | null;
  last_outcome: Outcome | null;
}

export interface ConversationDetail extends Conversation {
  questions: Question[];
}

export interface HistoryItem {
  question_id: number;
  conversation_id: number;
  text: string;
  textbook_title: string;
  status: RunStatus;
  outcome: Outcome | null;
  latency_ms: number | null;
  created_at: string;
}

/* ---------- teacher ---------- */
export type ReviewStatus = "open" | "answered" | "dismissed";

export interface TeacherReview {
  id: number;
  status: ReviewStatus;
  reason: "deferred" | "flagged";
  question_text: string;
  student_name: string;
  student_grade: number | null;
  textbook_title: string;
  student_note: string | null;
  created_at: string;
  resolved_at: string | null;
  response: PipelineResponse;
  teacher_answer: string | null;
}

export interface InsightItem {
  label: string;
  count: number;
  detail?: string;
}

export interface Insights {
  totals: { questions: number; answered: number; premise_corrected: number; deferred: number };
  misconceptions: InsightItem[];
  deferred_topics: InsightItem[];
  outcomes_by_day: { date: string; answered: number; premise_corrected: number; deferred: number }[];
}

/* ---------- research ---------- */
export type SystemKind = "ours" | "baseline" | "ablation" | "mock";

export interface SystemConfig {
  id: number;
  key: string;
  name: string;
  description: string;
  kind: SystemKind;
  params: Record<string, string | number | boolean>;
  is_active: boolean;
  est_seconds_per_question: number;
}

export type Slice = "S1" | "S2" | "S3" | "S4" | "S5";
export type Split = "train" | "calibration" | "dev" | "test";

export interface Dataset {
  id: number;
  name: string;
  slice: Slice;
  source: string;
  split: Split;
  corpus_version: string;
  item_count: number;
  license_note: string;
  content_sha256?: string;
  source_filename?: string;
  description: string;
  created_at: string;
}

export interface DatasetItem {
  id: number;
  external_id: string;
  question: string;
  options: string[];
  gold_answer: string;
  gold_option: number | null;
  lesson_title: string | null;
  scope_max_chapter: number | null;
  is_answerable: boolean;
  has_false_premise: boolean;
  false_premise_statement: string | null;
}

export type ExperimentStatus =
  | "draft"
  | "queued"
  | "running"
  | "awaiting_evaluation"
  | "succeeded"
  | "failed"
  | "cancelled";

export interface MetricValue {
  value: number | null;
  ci_low?: number | null;
  ci_high?: number | null;
}

/**
 * Recorded with a metric snapshot so a development run cannot be presented as
 * evidence for the research proposal after its settings have changed.
 */
export interface ExperimentProvenance {
  status: "research_ready" | "development_only";
  research_ready: boolean;
  reasons: string[];
  /** "dev" for ablation runs on the development split (proposal §7.2). */
  evidence_scope?: "test" | "dev";
  pipeline_mode?: string;
  system_key?: string;
  generator_model?: string | null;
  seed?: number;
  corpus_version?: {
    id: number;
    name: string;
    status: string;
    embedding_model: string;
    chunk_size_words: number;
  } | null;
  datasets?: Array<{
    id: number;
    name: string;
    source: string;
    slice: Slice;
    split: Split;
    item_count: number;
    license_note: string;
    content_sha256?: string | null;
    source_filename?: string | null;
  }>;
  verifier?: {
    configured_backend: string;
    configured_models_present: Record<string, boolean>;
    actual_neural_checks?: string[] | null;
    actual_neural_checks_attested?: boolean;
  };
  retrieval?: {
    dense_backend: string;
    fusion: string;
    reranker: string | null;
  };
  scope_check?: {
    backend: string;
    semantic_similarity: boolean;
  };
  triage_policy?: {
    version: string;
    training_dataset_id: number | null;
    training_split: Split | null;
    file_available: boolean;
  } | null;
  gate_calibration?: {
    id: number;
    dataset_id: number;
    dataset_split: Split;
    alpha: number;
    lambda_hat: number;
    n: number;
  } | null;
  judge_sources?: Array<"rule" | "nli" | "llm" | string>;
}

export interface Metrics {
  accuracy: MetricValue;
  selective_accuracy?: MetricValue;
  harmful_rate: MetricValue;
  coverage: MetricValue;
  aurc: MetricValue;
  premise_detection: MetricValue;
  premise_precision?: MetricValue;
  premise_recall?: MetricValue;
  abstention_recall: MetricValue;
  over_abstention: MetricValue;
  osr: MetricValue;
  mean_latency_ms: MetricValue;
  p95_latency_ms?: MetricValue;
  mean_llm_calls: MetricValue;
  provenance?: ExperimentProvenance;
}

export type MetricName = keyof Omit<Metrics, "provenance">;

export interface Experiment {
  id: string;
  name: string;
  system: { key: string; name: string; kind: SystemKind };
  datasets: { id: number; name: string; slice: Slice }[];
  corpus_version: string;
  generator_model: string;
  seed: number;
  status: ExperimentStatus;
  items_done: number;
  items_total: number;
  eta_seconds: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  created_by: string;
  notes: string;
  metrics: Metrics | null;
}

export interface ItemResult {
  id: number;
  item_id: number;
  question: string;
  slice: Slice;
  outcome: Outcome;
  predicted_answer: string;
  gold_answer: string;
  is_correct: boolean;
  is_harmful: boolean;
  abstained: boolean;
  premise_detected: boolean | null;
  osr: number;
  latency_ms: number;
  llm_calls: number;
  run_id: string;
  judge_source: "rule" | "nli" | "llm";
}

export interface SliceBreakdown {
  slice: Slice;
  n: number;
  accuracy: number;
  harmful_rate: number;
  abstention_rate: number;
}

export interface CompareData {
  experiments: Experiment[];
  risk_coverage: Array<{ coverage: number } & Record<string, number>>;
  failure_types: Array<{ failure_type: FailureType } & Record<string, number>>;
  per_slice: Array<{ slice: Slice } & Record<string, number>>;
}

export interface GateCalibration {
  id: number;
  system_key: string;
  alpha: number;
  lambda_hat: number;
  n: number;
  computed_at: string;
  is_active: boolean;
}

/* ---------- annotation ---------- */
export type AnnotationTaskType =
  | "premise_validation"
  | "oos_verification"
  | "claim_support"
  | "response_rating"
  | "judge_validation"
  | "dataset_review";

export interface LabelOption {
  value: string;
  label: string;
  shortcut: string;
  description?: string;
  tone?: "green" | "red" | "amber" | "gray" | "blue";
}

export interface RatingScale {
  key: string;
  label: string;
  min: number;
  max: number;
  low_label: string;
  high_label: string;
}

export interface LabelSchema {
  kind: "choice" | "ratings" | "dataset_review";
  options?: LabelOption[];
  scales?: RatingScale[];
  allow_comment: boolean;
  review_protocol?: { version: number; required_reviewers: number; corpus_version_id: number };
}

export interface AnnotationTask {
  id: number;
  type: AnnotationTaskType;
  title: string;
  description: string;
  guidelines: string;
  label_schema: LabelSchema;
  blind: boolean;
  status: "draft" | "active" | "completed";
  item_count: number;
  my_done: number;
  my_target: number;
  created_at: string;
  created_by: string;
  annotators: { name: string; done: number; target: number }[];
}

export interface AnnotationPayload {
  question: string;
  options?: string[];
  statement?: string;
  response?: {
    system_label: string | null;
    short_answer: string;
    explanation: string[];
    outcome?: Outcome;
  };
  evidence?: { text: string; source: string }[];
  claim?: string;
  gold_answer?: string;
  note?: string;
  public_review?: {
    schema_version: number;
    record_sha256: string;
    corpus_version_id: number;
    source_manifest_sha256: string;
    record: {
      slice?: Slice;
      is_answerable?: boolean;
      has_false_premise?: boolean;
      false_premise_statement?: string;
      gold_answer?: string;
      gold_option?: string;
      metadata?: { scope_max_chapter_id?: number; [key: string]: unknown };
      [key: string]: unknown;
    };
    textbook: { id: number; title: string };
    original_scope: { id: number; number: number; title: string };
    evidence: { chunk_id: number; lesson_id: number; chapter_id: number; text: string; source: string }[];
  };
  /** A local model's suggestion for a dataset-review item: shown to reviewers, never a label. */
  assistance?: ReviewAssistance;
}

export interface ReviewSuggestion {
  rationale: string;
  /** The learner passage (L1, L2…) that answers the question, or "". */
  answering_passage: string;
  decision: "approve" | "reject";
  slice: Slice;
  is_answerable: boolean;
  has_false_premise: boolean;
  false_premise_statement: string;
  gold_answer: string;
  concerns: string[];
}

export interface ReviewAssistance {
  schema_version: number;
  kind: "model_suggestion_not_a_label";
  prompt_version: string;
  model: { name: string | null; server: string; model_path: string | null; build: string | null };
  created_at: string;
  suggestion: ReviewSuggestion;
  /** Whether an approval would pass the review form's own label rules. */
  consistent: boolean;
  learner_passages: {
    ref: string;
    chunk_id: number;
    textbook: string;
    lesson: string;
    chapter_number: number;
    text: string;
    score: number;
  }[];
}

export interface AnnotationItem {
  id: number;
  task_id: number;
  position: number;
  payload: AnnotationPayload;
}

export interface NextItem {
  item: AnnotationItem | null;
  done: number;
  total: number;
  /** Dataset-review slices the researcher has put on hold; their questions are not offered. */
  held_slices?: string[];
  held?: number;
}

export interface AnnotationInput {
  labels: Record<string, string | number | boolean>;
  comment?: string;
  time_spent_ms: number;
  skipped?: boolean;
}

export interface Agreement {
  metric: "cohen_kappa" | "krippendorff_alpha";
  value: number | null;
  interpretation: string;
  overlap_items: number;
  label_distribution: { label: string; count: number }[];
}

export interface DatasetReviewDecision {
  id: number;
  labels: Record<string, string | number | boolean>;
  adjudicated_by: number;
  adjudicated_by_name?: string;
  rationale?: string;
  created_at: string;
}

/** agree/disagree: every review is in and the labels match (or not); waiting: reviews missing. */
export type ReviewAgreement = "agree" | "disagree" | "waiting";
export type ReviewStatusFilter = "all" | "agree" | "disagree" | "waiting" | "decided";

export interface DatasetReviewStatus {
  count: number;
  next: string | null;
  previous: string | null;
  results: {
    id: number;
    position: number;
    question: string;
    review_count: number;
    agreement?: ReviewAgreement;
    /** Label fields the reviewers differ on. */
    differences?: string[];
    decision: DatasetReviewDecision | null;
  }[];
  summary: {
    pending: number;
    ready_for_adjudication: number;
    agreed?: number;
    disagreed?: number;
    approved: number;
    rejected: number;
    total: number;
  };
}

/** What importing a reviewer's workbook adds (or, in a dry run, would add). */
export interface ReviewImportSummary {
  task_id: number;
  annotator: string;
  annotator_name: string;
  exported_at: string | null;
  in_file: number;
  added: number;
  already_present: number;
  dry_run: boolean;
  file_sha256: string | null;
}

export interface AcceptAgreedResult {
  accepted: number;
  failed: { item_id: number; error: string }[];
  remaining: number;
}

export interface DatasetItemReviews {
  item: AnnotationItem;
  annotations: {
    id: number;
    annotator: number;
    annotator_name: string;
    labels: Record<string, string | number | boolean>;
    comment: string;
    created_at: string;
  }[];
  decision: DatasetReviewDecision | null;
  required_reviewers: number;
}

/* ---------- system ---------- */
export interface QueueJob {
  id: string;
  kind: "question" | "experiment_batch" | "index_build" | "ingestion" | "metrics";
  label: string;
  enqueued_at: string;
  priority: "high" | "normal";
}

export interface SystemHealth {
  mock: boolean;
  database: { status: "ok" | "down"; engine: string; latency_ms: number; size_mb: number };
  worker: { status: "online" | "offline"; last_heartbeat: string | null; concurrency: number };
  llm_server: {
    status: "online" | "offline" | "not_started";
    model: string | null;
    base_url: string;
    tokens_per_second: number | null;
  };
  gpu: { name: string; vram_total_mb: number; vram_used_mb: number } | null;
  queue: { running: QueueJob | null; waiting: QueueJob[] };
  performance: { pilot: PilotMeasurement | null; recent_runs: RecentRunsPerformance | null };
}

/** The newest `manage.py pilot_generator` file: a pilot measurement, not a benchmark. */
export interface PilotMeasurement {
  file: string;
  date: string | null;
  model: string | null;
  build: string | null;
  attested: boolean;
  calls: number | null;
  errors: number | null;
  json_valid_rate: number | null;
  generated_tokens_per_second: number | null;
  draft_latency_p50_ms: number | null;
  draft_latency_p95_ms: number | null;
  peak_vram_mb: number | null;
  /** Proposal §8.1–8.2 ranges, [low, high]. */
  estimate_tokens_per_second: [number, number] | null;
  estimate_vram_gb: [number, number] | null;
}

/** End-to-end figures of the latest successful real-pipeline runs (mock runs excluded). */
export interface RecentRunsPerformance {
  n: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
  tokens_per_second: number | null;
  peak_vram_mb: number | null;
}

/** Live progress of a review campaign (GET annotation-tasks/{id}/live-progress/). */
export type CampaignStage =
  | "not_started"
  | "partly_reviewed"
  | "awaiting_adjudication"
  | "approved"
  | "rejected"
  | "confirmed"
  | "not_unanimous";

export type AuditState = "not_started" | "too_early" | "on_track" | "at_risk" | "passed" | "failed";

export interface CampaignProgress {
  task: { id: number; title: string; type: AnnotationTaskType; status: string };
  generated_at: string;
  required_reviewers: number;
  totals: { items: number; reviews_done: number; reviews_needed: number; items_with_reviews: number };
  stages: Partial<Record<CampaignStage, number>>;
  throughput: {
    last_hour: number;
    last_24h: number;
    per_hour_24h: number;
    remaining_reviews: number;
    eta_hours: number | null;
  };
  reviewers: { id: number; name: string; done: number; target: number; last_active: string | null; last_hour: number }[];
  strata: { stratum: string; items: number; reviewed: number; approved: number; rejected: number }[] | null;
  audit:
    | {
        slice: string;
        sample: number;
        adjudicated: number;
        rejected: number;
        corrected: number;
        error_rate: number | null;
        error_rate_upper_95: number | null;
        threshold: number;
        state: AuditState;
      }[]
    | null;
  labels: { label: string; count: number }[] | null;
  export_ready: boolean;
  blockers: string[];
}
