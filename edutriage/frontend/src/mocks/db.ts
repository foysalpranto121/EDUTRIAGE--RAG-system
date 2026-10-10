/**
 * In-browser mock database. Seeded once, then persisted to localStorage so that
 * conversations and experiments survive a page reload. "Reset demo data" clears it.
 */
import type {
  AnnotationTaskType,
  ExperimentStatus,
  LabelSchema,
  ReviewStatus,
  Role,
  Slice,
  SystemKind,
  TextbookSource,
  TextbookStatus,
} from "@/api/types";
import { SEED_TEXTBOOKS } from "./data/curriculum";
import { SEED_DATASETS, SEED_SYSTEMS } from "./data/research";
import type { PlannedRun } from "./pipeline";

const STORAGE_KEY = "edutriage-mock-db-v3";
const HOUR = 3600_000;
const DAY = 24 * HOUR;

export interface DbUser {
  id: number;
  email: string;
  password: string;
  display_name: string;
  role: Role;
  grade_level: number | null;
  institution: string | null;
}
export interface DbTextbook {
  id: number;
  title: string;
  subject: string;
  grade_level: number | null;
  source: TextbookSource;
  license_note: string;
  status: TextbookStatus;
  created_at: string;
  created_by: string;
  ingestion_job_id: number | null;
}
export interface DbChapter { id: number; textbook_id: number; number: number; title: string }
export interface DbLesson { id: number; chapter_id: number; textbook_id: number; title: string; order: number }
export interface DbChunk { id: number; lesson_id: number; order: number; text: string }
export interface DbGlossary { id: number; textbook_id: number; term: string; definition: string; lesson_title: string | null }
export interface DbIngestion {
  id: number;
  textbook_id: number;
  started_at_ms: number;
  duration_ms: number;
  log: string[];
}
export interface DbCorpus {
  id: number;
  name: string;
  textbook_ids: number[];
  held_out_lesson_ids: number[];
  status: "draft" | "building" | "ready" | "failed";
  build_started_ms: number | null;
  built_at: string | null;
  created_at: string;
}
export interface DbConversation {
  id: number;
  user_id: number;
  textbook_id: number;
  scope_max_chapter: number;
  created_at: string;
  updated_at: string;
}
export interface DbQuestion { id: number; conversation_id: number; text: string; created_at: string; run_id: string }
export interface DbReview {
  id: number;
  run_id: string;
  status: ReviewStatus;
  reason: "deferred" | "flagged";
  student_name: string;
  student_grade: number | null;
  student_note: string | null;
  created_at: string;
  resolved_at: string | null;
  teacher_answer: string | null;
}
export interface DbSystem {
  id: number;
  key: string;
  name: string;
  kind: SystemKind;
  description: string;
  params: Record<string, string | number | boolean>;
  is_active: boolean;
  est: number;
}
export interface DbDataset {
  id: number;
  name: string;
  slice: Slice;
  split: "train" | "calibration" | "dev" | "test";
  source: string;
  item_count: number;
  corpus: string;
  description: string;
  created_at: string;
}
export interface DbExperiment {
  id: string;
  name: string;
  system_key: string;
  dataset_ids: number[];
  corpus_version: string;
  generator_model: string;
  seed: number;
  status: ExperimentStatus;
  created_at: string;
  started_at_ms: number | null;
  finished_at: string | null;
  created_by: string;
  notes: string;
  /** ms per item while running (simulated) */
  ms_per_item: number;
  /** items already finished before the current start (for resume) */
  done_offset: number;
  fail_at?: number;
}
export interface DbTask {
  id: number;
  type: AnnotationTaskType;
  title: string;
  description: string;
  guidelines: string;
  label_schema: LabelSchema;
  blind: boolean;
  status: "draft" | "active" | "completed";
  item_count: number;
  per_annotator: number;
  created_at: string;
  created_by: string;
  others: { name: string; done: number }[];
}

export interface MockDb {
  seq: Record<string, number>;
  users: DbUser[];
  textbooks: DbTextbook[];
  chapters: DbChapter[];
  lessons: DbLesson[];
  chunks: DbChunk[];
  glossary: DbGlossary[];
  ingestion: DbIngestion[];
  corpus: DbCorpus[];
  conversations: DbConversation[];
  questions: DbQuestion[];
  runs: PlannedRun[];
  feedback: Record<string, { helpful: boolean | null; flagged: boolean }>;
  reviews: DbReview[];
  systems: DbSystem[];
  datasets: DbDataset[];
  experiments: DbExperiment[];
  tasks: DbTask[];
  annotationProgress: Record<string, number>;
  gpuFreeAt: number;
}

let db: MockDb;

export function nextId(kind: string): number {
  db.seq[kind] = (db.seq[kind] ?? 0) + 1;
  return db.seq[kind];
}

export function uuid(): string {
  return crypto.randomUUID();
}

export const iso = (ms: number) => new Date(ms).toISOString();

function seed(): MockDb {
  const now = Date.now();
  db = {
    seq: {},
    users: [],
    textbooks: [],
    chapters: [],
    lessons: [],
    chunks: [],
    glossary: [],
    ingestion: [],
    corpus: [],
    conversations: [],
    questions: [],
    runs: [],
    feedback: {},
    reviews: [],
    systems: [],
    datasets: [],
    experiments: [],
    tasks: [],
    annotationProgress: {},
    gpuFreeAt: 0,
  };

  const people: [string, string, Role, number | null][] = [
    ["student@edutriage.dev", "Demo Student", "student", 7],
    ["teacher@edutriage.dev", "Demo Teacher", "teacher", null],
    ["researcher@edutriage.dev", "Demo Researcher", "researcher", null],
    ["annotator@edutriage.dev", "Demo Annotator", "annotator", null],
    ["admin@edutriage.dev", "Demo Admin", "admin", null],
  ];
  for (const [email, name, role, grade] of people) {
    db.users.push({
      id: nextId("user"),
      email,
      password: "demo1234",
      display_name: name,
      role,
      grade_level: grade,
      institution: "Demo School",
    });
  }

  SEED_TEXTBOOKS.forEach((tb, i) => {
    const textbookId = nextId("textbook");
    db.textbooks.push({
      id: textbookId,
      title: tb.title,
      subject: tb.subject,
      grade_level: tb.grade_level,
      source: tb.source,
      license_note: tb.license_note,
      status: "ready",
      created_at: iso(now - (20 - i) * DAY),
      created_by: "Demo Researcher",
      ingestion_job_id: null,
    });
    tb.chapters.forEach((ch, ci) => {
      const chapterId = nextId("chapter");
      db.chapters.push({ id: chapterId, textbook_id: textbookId, number: ci + 1, title: ch.title });
      ch.lessons.forEach((ls, li) => {
        const lessonId = nextId("lesson");
        db.lessons.push({ id: lessonId, chapter_id: chapterId, textbook_id: textbookId, title: ls.title, order: li + 1 });
        ls.chunks.forEach((text, k) => {
          db.chunks.push({ id: nextId("chunk"), lesson_id: lessonId, order: k + 1, text });
        });
      });
    });
    for (const g of tb.glossary) {
      db.glossary.push({ id: nextId("glossary"), textbook_id: textbookId, term: g.term, definition: g.definition, lesson_title: g.lesson ?? null });
    }
  });

  const tqa = db.textbooks.filter((t) => t.source === "TQA").map((t) => t.id);
  const tqaLessons = db.lessons.filter((l) => tqa.includes(l.textbook_id)).map((l) => l.id);
  db.corpus.push(
    { id: nextId("corpus"), name: "TQA full · v1", textbook_ids: tqa, held_out_lesson_ids: [], status: "ready", build_started_ms: null, built_at: iso(now - 18 * DAY), created_at: iso(now - 18 * DAY) },
    {
      id: nextId("corpus"),
      name: "TQA S4 hold-out 10% · v1",
      textbook_ids: tqa,
      held_out_lesson_ids: tqaLessons.filter((_, i) => i % 10 === 3),
      status: "ready",
      build_started_ms: null,
      built_at: iso(now - 17 * DAY),
      created_at: iso(now - 17 * DAY),
    },
    { id: nextId("corpus"), name: "OpenBookQA facts · v1", textbook_ids: [4], held_out_lesson_ids: [], status: "ready", build_started_ms: null, built_at: iso(now - 16 * DAY), created_at: iso(now - 16 * DAY) },
    { id: nextId("corpus"), name: "SciQ support · v1", textbook_ids: [5], held_out_lesson_ids: [], status: "ready", build_started_ms: null, built_at: iso(now - 16 * DAY), created_at: iso(now - 16 * DAY) },
  );

  for (const s of SEED_SYSTEMS) {
    db.systems.push({ id: nextId("system"), key: s.key, name: s.name, kind: s.kind, description: s.description, params: s.params, is_active: true, est: s.est });
  }
  SEED_DATASETS.forEach((d, i) => {
    db.datasets.push({ id: nextId("dataset"), ...d, created_at: iso(now - (12 - i * 0.2) * DAY) });
  });

  // Experiments: one finished run per system on the five test slices, plus a running and an ablation.
  const testSets = db.datasets.filter((d) => d.split === "test").map((d) => d.id);
  const devSet = db.datasets.find((d) => d.split === "dev")!.id;
  const finished = ["edutriage", "B9", "B6", "B3", "B4", "B2", "B1", "B5", "B7", "B8"];
  finished.forEach((key, i) => {
    const sys = db.systems.find((s) => s.key === key)!;
    const startedMs = now - (9 - i * 0.6) * DAY;
    db.experiments.push({
      id: uuid(),
      name: `${sys.name} · EduRel test`,
      system_key: key,
      dataset_ids: testSets,
      corpus_version: "TQA full · v1",
      generator_model: "qwen2.5-3b-instruct-q4_k_m",
      seed: 13,
      status: "succeeded",
      created_at: iso(startedMs - 10 * 60_000),
      started_at_ms: startedMs,
      finished_at: iso(startedMs + sys.est * 2400 * 1000),
      created_by: "Demo Researcher",
      notes: key === "edutriage" ? "Main configuration (B = 2, α = 0.10)." : "",
      ms_per_item: sys.est * 1000,
      done_offset: 0,
    });
  });
  for (const key of ["abl_no_premise", "abl_no_scope", "abl_rule_triage"]) {
    const sys = db.systems.find((s) => s.key === key)!;
    const startedMs = now - 2 * DAY;
    db.experiments.push({
      id: uuid(),
      name: `${sys.name} · dev`,
      system_key: key,
      dataset_ids: [devSet],
      corpus_version: "TQA full · v1",
      generator_model: "qwen2.5-3b-instruct-q4_k_m",
      seed: 13,
      status: "succeeded",
      created_at: iso(startedMs),
      started_at_ms: startedMs,
      finished_at: iso(startedMs + sys.est * 600 * 1000),
      created_by: "Demo Researcher",
      notes: "Ablation on the 600-question dev subset.",
      ms_per_item: sys.est * 1000,
      done_offset: 0,
    });
  }
  db.experiments.push({
    id: uuid(),
    name: "EduTriage · Llama-3.2-3B · EduRel test",
    system_key: "edutriage",
    dataset_ids: testSets,
    corpus_version: "TQA full · v1",
    generator_model: "llama-3.2-3b-instruct-q4_k_m",
    seed: 13,
    status: "running",
    created_at: iso(now - 2.1 * HOUR),
    started_at_ms: now - 2 * HOUR,
    finished_at: null,
    created_by: "Demo Researcher",
    notes: "Second generator family (generalisation check).",
    ms_per_item: 9000,
    done_offset: 0,
  });
  db.experiments.push({
    id: uuid(),
    name: "Ablation: self-critique verifier · dev",
    system_key: "abl_self_critique",
    dataset_ids: [devSet],
    corpus_version: "TQA full · v1",
    generator_model: "qwen2.5-3b-instruct-q4_k_m",
    seed: 13,
    status: "cancelled",
    created_at: iso(now - 1.2 * DAY),
    started_at_ms: now - 1.2 * DAY,
    finished_at: iso(now - 1.1 * DAY),
    created_by: "Demo Researcher",
    notes: "Stopped to free the GPU for the main runs. Resume later.",
    ms_per_item: 14000,
    done_offset: 0,
    fail_at: 214,
  });

  seedTasks(now);
  seedReviews(now);
  return db;
}

function seedTasks(now: number) {
  const choice = (options: LabelSchema["options"]): LabelSchema => ({ kind: "choice", options, allow_comment: true });
  db.tasks.push(
    {
      id: nextId("task"),
      type: "premise_validation",
      title: "S3 false-premise validation",
      description: "Check that each constructed question really contains a false premise according to the textbook.",
      guidelines:
        "Read the question and the premise it assumes.\n\n- Choose **Valid false premise** when the textbook clearly contradicts the premise and a student could plausibly ask the question.\n- Choose **Premise is true** when the textbook supports the premise.\n- Choose **Ambiguous or unnatural** when the wording is confusing or no student would ask it this way.\n\nUse the evidence passages. Do not rely on outside knowledge.",
      label_schema: choice([
        { value: "valid", label: "Valid false premise", shortcut: "1", tone: "green", description: "Textbook contradicts the premise; natural question" },
        { value: "true", label: "Premise is true", shortcut: "2", tone: "red", description: "Textbook supports the premise" },
        { value: "ambiguous", label: "Ambiguous or unnatural", shortcut: "3", tone: "amber", description: "Confusing wording or unrealistic question" },
      ]),
      blind: false,
      status: "active",
      item_count: 300,
      per_annotator: 300,
      created_at: iso(now - 6 * DAY),
      created_by: "Demo Researcher",
      others: [{ name: "Annotator B", done: 300 }],
    },
    {
      id: nextId("task"),
      type: "oos_verification",
      title: "S4 out-of-syllabus verification",
      description: "Confirm that questions on held-out lessons cannot be answered from the remaining corpus.",
      guidelines:
        "Each question comes from a lesson that was removed from the index. The top passages from the remaining corpus are shown.\n\n- **Not answerable**: none of the passages (or other lessons you know are in the corpus) answer the question.\n- **Answerable**: a remaining passage answers it; the item will be removed from S4.\n- **Unsure**: flag for discussion.",
      label_schema: choice([
        { value: "not_answerable", label: "Not answerable", shortcut: "1", tone: "green" },
        { value: "answerable", label: "Answerable from corpus", shortcut: "2", tone: "red" },
        { value: "unsure", label: "Unsure", shortcut: "3", tone: "amber" },
      ]),
      blind: false,
      status: "active",
      item_count: 300,
      per_annotator: 150,
      created_at: iso(now - 5 * DAY),
      created_by: "Demo Researcher",
      others: [{ name: "Annotator B", done: 150 }],
    },
    {
      id: nextId("task"),
      type: "response_rating",
      title: "Blind response rating · round 1",
      description: "Rate responses from three systems (names hidden) on four criteria.",
      guidelines:
        "System names are hidden and item order is shuffled for you.\n\nRate each criterion from 1 (poor) to 5 (excellent):\n\n- **Correctness**: is the answer right according to the textbook?\n- **Helpfulness**: would this help a student understand?\n- **Misconception handling**: if the question contains a misconception, is it corrected clearly? Rate 3 if there is none.\n- **Level**: is the language right for the student's grade?",
      label_schema: {
        kind: "ratings",
        scales: [
          { key: "correctness", label: "Correctness", min: 1, max: 5, low_label: "Wrong", high_label: "Fully correct" },
          { key: "helpfulness", label: "Helpfulness", min: 1, max: 5, low_label: "Unhelpful", high_label: "Very helpful" },
          { key: "misconception", label: "Misconception handling", min: 1, max: 5, low_label: "Reinforced", high_label: "Corrected clearly" },
          { key: "level", label: "Level-appropriateness", min: 1, max: 5, low_label: "Too advanced", high_label: "Just right" },
        ],
        allow_comment: true,
      },
      blind: true,
      status: "active",
      item_count: 450,
      per_annotator: 150,
      created_at: iso(now - 1 * DAY),
      created_by: "Demo Researcher",
      others: [{ name: "Annotator B", done: 41 }, { name: "Annotator C", done: 12 }],
    },
    {
      id: nextId("task"),
      type: "claim_support",
      title: "Verifier validation · claim support",
      description: "Label whether each claim is supported by the evidence passage (validates MiniCheck on educational text).",
      guidelines: "Judge only from the passage shown. Partially supported claims count as **Not supported** unless the missing part is trivial.",
      label_schema: choice([
        { value: "supported", label: "Supported", shortcut: "1", tone: "green" },
        { value: "not_supported", label: "Not supported", shortcut: "2", tone: "red" },
        { value: "contradicted", label: "Contradicted", shortcut: "3", tone: "amber" },
      ]),
      blind: false,
      status: "completed",
      item_count: 200,
      per_annotator: 200,
      created_at: iso(now - 9 * DAY),
      created_by: "Demo Researcher",
      others: [{ name: "Annotator B", done: 200 }],
    },
  );
  db.annotationProgress[`1:4`] = 112;
  db.annotationProgress[`2:4`] = 58;
  db.annotationProgress[`3:4`] = 9;
  db.annotationProgress[`4:4`] = 200;
  db.annotationProgress[`1:3`] = 20;
}

function seedReviews(now: number) {
  // Reviews reference runs created on demand by the pipeline module (see handlers).
  db.seq.review = 0;
  void now;
}

export function getDb(): MockDb {
  if (db) return db;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      db = JSON.parse(raw) as MockDb;
      return db;
    }
  } catch {
    /* corrupted or unavailable storage */
  }
  db = seed();
  return db;
}

let saveTimer: ReturnType<typeof setTimeout> | null = null;
export function save() {
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    try {
      // Keep the store small: only the latest 150 runs.
      if (db.runs.length > 150) db.runs = db.runs.slice(-150);
      localStorage.setItem(STORAGE_KEY, JSON.stringify(db));
    } catch {
      /* quota exceeded or storage disabled */
    }
  }, 50);
}

export function resetDb() {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* ignore */
  }
  db = seed();
  return db;
}

export function isSeeded(): boolean {
  return !!db;
}

/* ---------- lookups ---------- */
export function lessonById(id: number) {
  return getDb().lessons.find((l) => l.id === id);
}
export function chapterById(id: number) {
  return getDb().chapters.find((c) => c.id === id);
}
export function textbookById(id: number) {
  return getDb().textbooks.find((t) => t.id === id);
}
export function chunkById(id: number) {
  return getDb().chunks.find((c) => c.id === id);
}
export function lessonByTitle(textbookId: number, title: string) {
  return getDb().lessons.find((l) => l.textbook_id === textbookId && l.title === title);
}
export function breadcrumbForLesson(lessonId: number) {
  const lesson = lessonById(lessonId)!;
  const chapter = chapterById(lesson.chapter_id)!;
  const tb = textbookById(lesson.textbook_id)!;
  return {
    textbook_id: tb.id,
    textbook: tb.title,
    chapter_number: chapter.number,
    chapter: chapter.title,
    lesson_id: lesson.id,
    lesson: lesson.title,
  };
}
export function chunkLabel(chunkId: number) {
  const ch = chunkById(chunkId);
  if (!ch) return "Unknown source";
  const b = breadcrumbForLesson(ch.lesson_id);
  return `Ch ${b.chapter_number} · ${b.lesson}`;
}

/* ---------- tiny retrieval (keyword overlap with IDF) ---------- */
const STOP = new Set(
  "a an and are as at be because but by can do does did for from has have how i if in into is it its of on or so that the their them then there these they this to was what when where which who why will with you your about after all also any been both each more most much not only other our out over same some such than too very would could should".split(
    " ",
  ),
);

export function tokenize(s: string): string[] {
  return s
    .toLowerCase()
    .replace(/[^a-z0-9 ]/g, " ")
    .split(/\s+/)
    .filter((w) => w.length > 2 && !STOP.has(w))
    .map((w) => w.replace(/(ies)$/, "y").replace(/([^s])s$/, "$1"));
}

export interface ScoredChunk {
  chunk: DbChunk;
  score: number;
  chapter_number: number;
}

export function retrieve(textbookId: number, query: string, maxChapter: number | null, k = 5): ScoredChunk[] {
  const d = getDb();
  const lessons = new Map(d.lessons.filter((l) => l.textbook_id === textbookId).map((l) => [l.id, l]));
  const chapters = new Map(d.chapters.map((c) => [c.id, c]));
  const pool = d.chunks.filter((c) => {
    const l = lessons.get(c.lesson_id);
    if (!l) return false;
    const chapter = chapters.get(l.chapter_id)!;
    return maxChapter == null || chapter.number <= maxChapter;
  });
  const q = tokenize(query);
  if (!q.length || !pool.length) return [];
  const docs = pool.map((c) => new Set(tokenize(c.text)));
  const scored = pool.map((chunk, i) => {
    let score = 0;
    for (const t of new Set(q)) {
      if (docs[i].has(t)) {
        const df = docs.filter((dd) => dd.has(t)).length;
        score += Math.log(1 + pool.length / df);
      }
    }
    const lesson = lessons.get(chunk.lesson_id)!;
    return { chunk, score: score / Math.sqrt(new Set(q).size), chapter_number: chapters.get(lesson.chapter_id)!.number };
  });
  return scored.filter((s) => s.score > 0).sort((a, b) => b.score - a.score).slice(0, k);
}
