import { http } from "msw";
import type {
  Chapter,
  Conversation,
  ConversationDetail,
  CorpusVersion,
  HistoryItem,
  IngestionJob,
  Insights,
  Question,
  SystemHealth,
  TeacherReview,
  Textbook,
  User,
} from "@/api/types";
import {
  breadcrumbForLesson,
  chunkById,
  getDb,
  iso,
  lessonById,
  nextId,
  resetDb,
  save,
  textbookById,
  type DbConversation,
  type DbCorpus,
  type DbReview,
  type DbTextbook,
  type DbUser,
} from "../db";
import { suggestionsFor } from "../data/scenarios";
import { materializeRun, materializeTrace, runState, type PlannedRun } from "../pipeline";
import { seedActivity } from "../activity";
import { createRun, resolveRun } from "../runs";
import { apiError, guard, issueTokens, json, latency, paginate, param, u } from "../http";

const publicUser = (x: DbUser): User => ({
  id: x.id,
  email: x.email,
  display_name: x.display_name,
  role: x.role,
  grade_level: x.grade_level,
  institution: x.institution,
});

/* ---------- curriculum serializers ---------- */
function ingestionState(textbook: DbTextbook) {
  const db = getDb();
  const job = db.ingestion.find((j) => j.id === textbook.ingestion_job_id);
  if (!job) return null;
  const progress = Math.min(1, (Date.now() - job.started_at_ms) / job.duration_ms);
  if (progress >= 1 && textbook.status === "processing") {
    textbook.status = "ready";
    save();
  }
  return { job, progress };
}

function serializeTextbook(t: DbTextbook): Textbook {
  const db = getDb();
  ingestionState(t);
  const lessons = db.lessons.filter((l) => l.textbook_id === t.id);
  const lessonIds = new Set(lessons.map((l) => l.id));
  return {
    ...t,
    chapter_count: db.chapters.filter((c) => c.textbook_id === t.id).length,
    lesson_count: lessons.length,
    chunk_count: db.chunks.filter((c) => lessonIds.has(c.lesson_id)).length,
  };
}

function serializeIngestion(textbook: DbTextbook): IngestionJob | null {
  const st = ingestionState(textbook);
  if (!st) return null;
  const { job, progress } = st;
  const visible = Math.max(1, Math.ceil(progress * job.log.length));
  return {
    id: job.id,
    textbook_id: textbook.id,
    status: progress >= 1 ? "succeeded" : "running",
    progress: Math.round(progress * 100),
    log: job.log.slice(0, visible),
    started_at: iso(job.started_at_ms),
    finished_at: progress >= 1 ? iso(job.started_at_ms + job.duration_ms) : null,
  };
}

function serializeCorpus(c: DbCorpus): CorpusVersion {
  const db = getDb();
  let progress = c.status === "ready" ? 100 : 0;
  if (c.status === "building" && c.build_started_ms) {
    const p = Math.min(1, (Date.now() - c.build_started_ms) / 9000);
    progress = Math.round(p * 100);
    if (p >= 1) {
      c.status = "ready";
      c.built_at = iso(c.build_started_ms + 9000);
      save();
    }
  }
  const lessonIds = new Set(
    db.lessons.filter((l) => c.textbook_ids.includes(l.textbook_id) && !c.held_out_lesson_ids.includes(l.id)).map((l) => l.id),
  );
  return {
    id: c.id,
    name: c.name,
    textbooks: c.textbook_ids.map((id) => ({ id, title: textbookById(id)?.title ?? "Unknown" })),
    held_out_lesson_ids: c.held_out_lesson_ids,
    status: c.status,
    build_progress: progress,
    built_at: c.built_at,
    created_at: c.created_at,
    embedding_model: "bge-small-en-v1.5",
    chunk_size_words: 150,
    chunk_count: db.chunks.filter((ch) => lessonIds.has(ch.lesson_id)).length,
  };
}

/* ---------- uploaded textbook parsing (mock only) ---------- */
function chunkText(text: string, size = 150): string[] {
  const words = text.split(/\s+/).filter(Boolean);
  const out: string[] = [];
  for (let i = 0; i < words.length; i += size) out.push(words.slice(i, i + size).join(" "));
  return out;
}

function parseUpload(textbookId: number, text: string | null, filename: string) {
  const db = getDb();
  const log: string[] = [`Received ${filename}`];
  type Ch = { title: string; body: string[] };
  const chapters: Ch[] = [];
  if (text) {
    let current: Ch | null = null;
    for (const line of text.split(/\r?\n/)) {
      const m = line.match(/^\s*(?:#{1,2}\s+|chapter\s+\d+[:.\s-]*)(.+)$/i);
      if (m) {
        current = { title: m[1].trim(), body: [] };
        chapters.push(current);
      } else if (line.trim()) {
        if (!current) {
          current = { title: "Introduction", body: [] };
          chapters.push(current);
        }
        current.body.push(line.trim());
      }
    }
  }
  if (!chapters.length) {
    chapters.push({
      title: "Imported content",
      body: [
        "The mock API cannot extract text from PDF or DOCX files. The Django backend will extract and chunk the text. Upload a .txt or .md file to see real chunking in the mock.",
      ],
    });
  }
  let chunkCount = 0;
  chapters.forEach((ch, i) => {
    const chapterId = nextId("chapter");
    db.chapters.push({ id: chapterId, textbook_id: textbookId, number: i + 1, title: ch.title });
    const lessonId = nextId("lesson");
    db.lessons.push({ id: lessonId, chapter_id: chapterId, textbook_id: textbookId, title: ch.title, order: 1 });
    chunkText(ch.body.join(" ")).forEach((c, k) => {
      db.chunks.push({ id: nextId("chunk"), lesson_id: lessonId, order: k + 1, text: c });
      chunkCount++;
    });
  });
  log.push(
    `Detected ${chapters.length} chapter${chapters.length === 1 ? "" : "s"}`,
    `Split text into ${chunkCount} chunks (~150 words each)`,
    "Extracted glossary candidates (0 confirmed)",
    "Built BM25 index",
    "Embedded chunks with bge-small-en-v1.5",
    "Textbook ready",
  );
  return log;
}

/* ---------- tutor serializers ---------- */
function runById(id: string): PlannedRun | undefined {
  return resolveRun(id);
}

function serializeConversation(c: DbConversation): Conversation {
  const db = getDb();
  const qs = db.questions.filter((q) => q.conversation_id === c.id);
  const last = qs[qs.length - 1];
  const lastRun = last ? runById(last.run_id) : undefined;
  const chapter = db.chapters.find((ch) => ch.textbook_id === c.textbook_id && ch.number === c.scope_max_chapter);
  const lastState = lastRun ? runState(lastRun) : null;
  return {
    id: c.id,
    textbook: { id: c.textbook_id, title: textbookById(c.textbook_id)?.title ?? "Unknown" },
    scope_max_chapter: { number: c.scope_max_chapter, title: chapter?.title ?? "" },
    created_at: c.created_at,
    updated_at: c.updated_at,
    question_count: qs.length,
    last_question: last?.text ?? null,
    last_outcome: lastState?.status === "succeeded" ? (lastRun!.response?.outcome ?? null) : null,
  };
}

function serializeQuestion(q: { id: number; text: string; created_at: string; run_id: string }): Question {
  const run = runById(q.run_id)!;
  return { id: q.id, text: q.text, created_at: q.created_at, run: materializeRun(run) };
}

function conversationDetail(c: DbConversation): ConversationDetail {
  const db = getDb();
  return {
    ...serializeConversation(c),
    questions: db.questions.filter((q) => q.conversation_id === c.id).map(serializeQuestion),
  };
}

function addQuestion(c: DbConversation, text: string, userId: number) {
  const db = getDb();
  const run = createRun({ question: text, textbookId: c.textbook_id, scope: c.scope_max_chapter, userId });
  const q = { id: nextId("question"), conversation_id: c.id, text, created_at: iso(Date.now()), run_id: run.id };
  db.questions.push(q);
  c.updated_at = q.created_at;
  save();
  return { question: q, run };
}

function validateQuestion(text: unknown) {
  if (typeof text !== "string" || !text.trim()) return "Type a question first.";
  if (text.length > 500) return "Keep questions under 500 characters.";
  return null;
}

function serializeReview(r: DbReview): TeacherReview | null {
  const run = runById(r.run_id);
  if (!run) return null;
  const m = materializeRun(run);
  if (!m.response) return null;
  return {
    id: r.id,
    status: r.status,
    reason: r.reason,
    question_text: run.question_text,
    student_name: r.student_name,
    student_grade: r.student_grade,
    textbook_title: textbookById(run.textbook_id)?.title ?? "",
    student_note: r.student_note,
    created_at: r.created_at,
    resolved_at: r.resolved_at,
    response: m.response,
    teacher_answer: r.teacher_answer,
  };
}

/* ---------- handlers ---------- */
export const coreHandlers = [
  /* auth */
  http.post(u("auth/token/"), async ({ request }) => {
    await latency(250, 450);
    const body = (await request.json()) as { email?: string; password?: string };
    const user = getDb().users.find((x) => x.email.toLowerCase() === (body.email ?? "").toLowerCase().trim());
    if (!user || user.password !== body.password) {
      return apiError(401, "invalid_credentials", "Email or password is incorrect.");
    }
    return json(issueTokens(user));
  }),

  http.post(u("auth/token/refresh/"), async ({ request }) => {
    const body = (await request.json()) as { refresh?: string };
    const m = (body.refresh ?? "").match(/^mock-refresh\.(\d+)$/);
    const user = m ? getDb().users.find((x) => x.id === Number(m[1])) : undefined;
    if (!user) return apiError(401, "token_not_valid", "Refresh token is invalid.");
    return json({ access: issueTokens(user).access });
  }),

  http.post(u("auth/register/"), async ({ request }) => {
    await latency(300, 500);
    const body = (await request.json()) as Partial<DbUser>;
    const db = getDb();
    const errors: Record<string, string[]> = {};
    if (!body.display_name?.trim()) errors.display_name = ["Enter your name."];
    if (!body.email?.includes("@")) errors.email = ["Enter a valid email address."];
    else if (db.users.some((x) => x.email.toLowerCase() === body.email!.toLowerCase())) errors.email = ["An account with this email already exists."];
    if (!body.password || body.password.length < 8) errors.password = ["Use at least 8 characters."];
    if (Object.keys(errors).length) return apiError(400, "validation_error", "Check the highlighted fields.", errors);
    const user: DbUser = {
      id: nextId("user"),
      email: body.email!.trim(),
      password: body.password!,
      display_name: body.display_name!.trim(),
      role: "student",
      grade_level: body.grade_level ?? null,
      institution: body.institution ?? null,
    };
    db.users.push(user);
    save();
    return json(publicUser(user), 201);
  }),

  http.get(u("auth/me/"), async ({ request }) => {
    const g = guard(request);
    if (g.error) return g.error;
    return json(publicUser(g.user));
  }),

  /* curriculum */
  http.get(u("textbooks/"), async ({ request }) => {
    await latency();
    const g = guard(request);
    if (g.error) return g.error;
    return json(getDb().textbooks.map(serializeTextbook));
  }),

  http.post(u("textbooks/"), async ({ request }) => {
    await latency(400, 700);
    const g = guard(request, ["teacher", "researcher"]);
    if (g.error) return g.error;
    const form = await request.formData();
    const title = String(form.get("title") ?? "").trim();
    if (!title) return apiError(400, "validation_error", "Check the highlighted fields.", { title: ["Enter a title."] });
    const file = form.get("file");
    const db = getDb();
    const textbookId = nextId("textbook");
    let text: string | null = null;
    let filename = "no file";
    if (file && typeof file !== "string") {
      filename = `${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB)`;
      if (/\.(txt|md)$/i.test(file.name) || file.type.startsWith("text/")) text = await file.text();
    }
    const jobId = nextId("ingestion");
    const tb: DbTextbook = {
      id: textbookId,
      title,
      subject: String(form.get("subject") ?? "General Science"),
      grade_level: form.get("grade_level") ? Number(form.get("grade_level")) : null,
      source: (String(form.get("source") ?? "local") as DbTextbook["source"]) || "local",
      license_note: String(form.get("license_note") ?? "Local textbook · check licence before release"),
      status: "processing",
      created_at: iso(Date.now()),
      created_by: g.user.display_name,
      ingestion_job_id: jobId,
    };
    db.textbooks.push(tb);
    const log = parseUpload(textbookId, text, filename);
    db.ingestion.push({ id: jobId, textbook_id: textbookId, started_at_ms: Date.now(), duration_ms: 8000, log });
    save();
    return json(serializeTextbook(tb), 201);
  }),

  http.get(u("textbooks/:id/structure/"), async ({ request, params }) => {
    await latency();
    const g = guard(request);
    if (g.error) return g.error;
    const db = getDb();
    const tb = textbookById(Number(params.id));
    if (!tb) return apiError(404, "not_found", "Textbook not found.");
    const chapters: Chapter[] = db.chapters
      .filter((c) => c.textbook_id === tb.id)
      .sort((a, b) => a.number - b.number)
      .map((c) => ({
        id: c.id,
        number: c.number,
        title: c.title,
        lessons: db.lessons
          .filter((l) => l.chapter_id === c.id)
          .sort((a, b) => a.order - b.order)
          .map((l) => ({ id: l.id, title: l.title, order: l.order, chunk_count: db.chunks.filter((ch) => ch.lesson_id === l.id).length })),
      }));
    return json({ textbook: serializeTextbook(tb), chapters });
  }),

  http.get(u("textbooks/:id/glossary/"), async ({ request, params }) => {
    await latency();
    const g = guard(request);
    if (g.error) return g.error;
    return json(
      getDb()
        .glossary.filter((x) => x.textbook_id === Number(params.id))
        .map(({ id, term, definition, lesson_title }) => ({ id, term, definition, lesson_title })),
    );
  }),

  http.get(u("textbooks/:id/suggested-questions/"), async ({ request, params }) => {
    const g = guard(request);
    if (g.error) return g.error;
    const tb = textbookById(Number(params.id));
    return json(tb ? suggestionsFor(tb.title) : []);
  }),

  http.get(u("lessons/:id/"), async ({ request, params }) => {
    await latency();
    const g = guard(request);
    if (g.error) return g.error;
    const lesson = lessonById(Number(params.id));
    if (!lesson) return apiError(404, "not_found", "Lesson not found.");
    const breadcrumb = breadcrumbForLesson(lesson.id);
    const chunks = getDb()
      .chunks.filter((c) => c.lesson_id === lesson.id)
      .sort((a, b) => a.order - b.order)
      .map((c) => ({ id: c.id, lesson_id: c.lesson_id, order: c.order, text: c.text, word_count: c.text.split(/\s+/).length, breadcrumb }));
    return json({ id: lesson.id, title: lesson.title, breadcrumb, chunks });
  }),

  http.get(u("chunks/:id/"), async ({ request, params }) => {
    await latency(80, 160);
    const g = guard(request);
    if (g.error) return g.error;
    const c = chunkById(Number(params.id));
    if (!c) return apiError(404, "not_found", "Passage not found.");
    return json({ id: c.id, lesson_id: c.lesson_id, order: c.order, text: c.text, word_count: c.text.split(/\s+/).length, breadcrumb: breadcrumbForLesson(c.lesson_id) });
  }),

  http.get(u("ingestion-jobs/:id/"), async ({ request, params }) => {
    const g = guard(request);
    if (g.error) return g.error;
    const job = getDb().ingestion.find((j) => j.id === Number(params.id));
    const tb = job ? textbookById(job.textbook_id) : undefined;
    if (!tb) return apiError(404, "not_found", "Job not found.");
    return json(serializeIngestion(tb));
  }),

  http.get(u("corpus-versions/"), async ({ request }) => {
    await latency();
    const g = guard(request, ["teacher", "researcher"]);
    if (g.error) return g.error;
    return json(getDb().corpus.map(serializeCorpus).reverse());
  }),

  http.post(u("corpus-versions/"), async ({ request }) => {
    await latency(250, 400);
    const g = guard(request, ["researcher"]);
    if (g.error) return g.error;
    const body = (await request.json()) as { name: string; textbook_ids: number[]; held_out_percent: number };
    const db = getDb();
    if (!body.name?.trim()) return apiError(400, "validation_error", "Check the highlighted fields.", { name: ["Enter a name."] });
    if (!body.textbook_ids?.length) return apiError(400, "validation_error", "Check the highlighted fields.", { textbook_ids: ["Choose at least one textbook."] });
    const lessons = db.lessons.filter((l) => body.textbook_ids.includes(l.textbook_id)).map((l) => l.id);
    const every = body.held_out_percent > 0 ? Math.max(1, Math.round(100 / body.held_out_percent)) : 0;
    const c = {
      id: nextId("corpus"),
      name: body.name.trim(),
      textbook_ids: body.textbook_ids,
      held_out_lesson_ids: every ? lessons.filter((_, i) => i % every === every - 1) : [],
      status: "draft" as const,
      build_started_ms: null,
      built_at: null,
      created_at: iso(Date.now()),
    };
    db.corpus.push(c);
    save();
    return json(serializeCorpus(c), 201);
  }),

  http.post(u("corpus-versions/:id/build-index/"), async ({ request, params }) => {
    await latency();
    const g = guard(request, ["researcher"]);
    if (g.error) return g.error;
    const c = getDb().corpus.find((x) => x.id === Number(params.id));
    if (!c) return apiError(404, "not_found", "Corpus version not found.");
    c.status = "building";
    c.build_started_ms = Date.now();
    save();
    return json(serializeCorpus(c));
  }),

  /* tutor */
  http.get(u("conversations/"), async ({ request }) => {
    await latency();
    const g = guard(request);
    if (g.error) return g.error;
    const list = getDb()
      .conversations.filter((c) => c.user_id === g.user.id)
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      .map(serializeConversation);
    return json(list);
  }),

  http.post(u("conversations/"), async ({ request }) => {
    await latency(150, 300);
    const g = guard(request);
    if (g.error) return g.error;
    const body = (await request.json()) as { textbook_id: number; scope_max_chapter: number; question?: string };
    const db = getDb();
    if (!textbookById(body.textbook_id)) return apiError(400, "validation_error", "Choose a textbook.");
    if (body.question !== undefined) {
      const err = validateQuestion(body.question);
      if (err) return apiError(400, "validation_error", err, { question: [err] });
    }
    const now = iso(Date.now());
    const c: DbConversation = {
      id: nextId("conversation"),
      user_id: g.user.id,
      textbook_id: body.textbook_id,
      scope_max_chapter: body.scope_max_chapter,
      created_at: now,
      updated_at: now,
    };
    db.conversations.push(c);
    if (body.question) addQuestion(c, body.question.trim(), g.user.id);
    save();
    return json(conversationDetail(c), 201);
  }),

  http.get(u("conversations/:id/"), async ({ request, params }) => {
    await latency(60, 140);
    const g = guard(request);
    if (g.error) return g.error;
    const c = getDb().conversations.find((x) => x.id === Number(params.id));
    if (!c || (c.user_id !== g.user.id && g.user.role === "student")) return apiError(404, "not_found", "Conversation not found.");
    return json(conversationDetail(c));
  }),

  http.post(u("conversations/:id/questions/"), async ({ request, params }) => {
    await latency(120, 220);
    const g = guard(request);
    if (g.error) return g.error;
    const c = getDb().conversations.find((x) => x.id === Number(params.id));
    if (!c || c.user_id !== g.user.id) return apiError(404, "not_found", "Conversation not found.");
    const body = (await request.json()) as { text?: string };
    const err = validateQuestion(body.text);
    if (err) return apiError(400, "validation_error", err, { text: [err] });
    const { run } = addQuestion(c, body.text!.trim(), g.user.id);
    return json(materializeRun(run), 202);
  }),

  http.get(u("runs/:id/"), async ({ request, params }) => {
    const g = guard(request);
    if (g.error) return g.error;
    const run = runById(String(params.id));
    if (!run) return apiError(404, "not_found", "Run not found.");
    return json(materializeRun(run));
  }),

  http.get(u("runs/:id/trace/"), async ({ request, params }) => {
    await latency(40, 100);
    const g = guard(request);
    if (g.error) return g.error;
    const run = runById(String(params.id));
    if (!run) return apiError(404, "not_found", "Run not found.");
    let steps = materializeTrace(run);
    if (g.user.role === "student") steps = steps.map((s) => ({ ...s, signals: {}, decision: null, payload: null }));
    return json({ run_id: run.id, steps });
  }),

  http.post(u("runs/:id/cancel/"), async ({ request, params }) => {
    const g = guard(request);
    if (g.error) return g.error;
    const db = getDb();
    const run = runById(String(params.id));
    if (!run) return apiError(404, "not_found", "Run not found.");
    const st = runState(run);
    if (st.status === "queued" || st.status === "running") {
      run.cancelled_ms = Date.now();
      db.gpuFreeAt = Math.max(Date.now(), ...db.runs.filter((r) => r.cancelled_ms == null).map((r) => r.start_ms + r.total_ms));
      save();
    }
    return json(materializeRun(run));
  }),

  http.post(u("responses/:id/feedback/"), async ({ request, params }) => {
    await latency();
    const g = guard(request);
    if (g.error) return g.error;
    const db = getDb();
    const run = db.runs.find((r) => r.response_id === Number(params.id));
    if (!run) return apiError(404, "not_found", "Response not found.");
    const body = (await request.json()) as { helpful?: boolean; flagged?: boolean; flag_reason?: string };
    const fb = db.feedback[run.id] ?? { helpful: null, flagged: false };
    if (body.helpful !== undefined) fb.helpful = body.helpful;
    if (body.flagged !== undefined) fb.flagged = body.flagged;
    if (body.flag_reason) {
      fb.flagged = true;
      if (!db.reviews.some((r) => r.run_id === run.id)) {
        db.reviews.push({
          id: nextId("review"),
          run_id: run.id,
          status: "open",
          reason: "flagged",
          student_name: g.user.display_name,
          student_grade: g.user.grade_level,
          student_note: body.flag_reason,
          created_at: iso(Date.now()),
          resolved_at: null,
          teacher_answer: null,
        });
      }
    }
    db.feedback[run.id] = fb;
    save();
    return json({ ok: true });
  }),

  http.post(u("responses/:id/send-to-teacher/"), async ({ request, params }) => {
    await latency(200, 350);
    const g = guard(request);
    if (g.error) return g.error;
    const db = getDb();
    const run = db.runs.find((r) => r.response_id === Number(params.id));
    if (!run) return apiError(404, "not_found", "Response not found.");
    const body = (await request.json()) as { student_note?: string; note?: string };
    if (!db.reviews.some((r) => r.run_id === run.id)) {
      db.reviews.push({
        id: nextId("review"),
        run_id: run.id,
        status: "open",
        reason: "deferred",
        student_name: g.user.display_name,
        student_grade: g.user.grade_level,
        student_note: body.student_note?.trim() || body.note?.trim() || null,
        created_at: iso(Date.now()),
        resolved_at: null,
        teacher_answer: null,
      });
      save();
    }
    return json({ ok: true }, 201);
  }),

  http.get(u("history/"), async ({ request }) => {
    await latency();
    const g = guard(request);
    if (g.error) return g.error;
    const db = getDb();
    const outcome = param(request, "outcome");
    const search = (param(request, "search") ?? "").toLowerCase();
    const mine = new Set(db.conversations.filter((c) => c.user_id === g.user.id).map((c) => c.id));
    let items: HistoryItem[] = db.questions
      .filter((q) => mine.has(q.conversation_id))
      .map((q) => {
        const run = runById(q.run_id)!;
        const m = materializeRun(run);
        const c = db.conversations.find((x) => x.id === q.conversation_id)!;
        return {
          question_id: q.id,
          conversation_id: q.conversation_id,
          text: q.text,
          textbook_title: textbookById(c.textbook_id)?.title ?? "",
          status: m.status,
          outcome: m.response?.outcome ?? null,
          latency_ms: m.status === "succeeded" ? m.elapsed_ms : null,
          created_at: q.created_at,
        };
      })
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    if (outcome && outcome !== "all") items = items.filter((i) => i.outcome === outcome);
    if (search) items = items.filter((i) => i.text.toLowerCase().includes(search));
    return json(paginate(items, request, 15));
  }),

  /* teacher */
  http.get(u("reviews/"), async ({ request }) => {
    await latency();
    const g = guard(request, ["teacher"]);
    if (g.error) return g.error;
    const status = param(request, "status") ?? "open";
    const list = getDb()
      .reviews.filter((r) => r.status === status)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .map(serializeReview)
      .filter(Boolean);
    return json(list);
  }),

  http.patch(u("reviews/:id/"), async ({ request, params }) => {
    await latency(200, 350);
    const g = guard(request, ["teacher"]);
    if (g.error) return g.error;
    const r = getDb().reviews.find((x) => x.id === Number(params.id));
    if (!r) return apiError(404, "not_found", "Review not found.");
    const body = (await request.json()) as { status: "answered" | "dismissed"; teacher_answer?: string };
    if (body.status === "answered" && !body.teacher_answer?.trim()) {
      return apiError(400, "validation_error", "Write an answer before sending.", { teacher_answer: ["Write an answer."] });
    }
    r.status = body.status;
    r.teacher_answer = body.teacher_answer?.trim() || null;
    r.resolved_at = iso(Date.now());
    save();
    return json(serializeReview(r));
  }),

  http.get(u("insights/"), async ({ request }) => {
    await latency();
    const g = guard(request, ["teacher"]);
    if (g.error) return g.error;
    const days = 14;
    const now = new Date();
    const series = Array.from({ length: days }, (_, i) => {
      const d = new Date(now);
      d.setDate(now.getDate() - (days - 1 - i));
      const weekday = d.getDay();
      const base = weekday === 0 || weekday === 6 ? 6 : 22;
      const wave = Math.round(6 * Math.sin(i / 2));
      return {
        date: d.toISOString().slice(0, 10),
        answered: base + wave + (i % 3),
        premise_corrected: Math.max(1, Math.round((base + wave) * 0.22)),
        deferred: Math.max(1, Math.round((base - wave) * 0.12)),
      };
    });
    const totals = series.reduce(
      (acc, d) => ({
        questions: acc.questions + d.answered + d.premise_corrected + d.deferred,
        answered: acc.answered + d.answered,
        premise_corrected: acc.premise_corrected + d.premise_corrected,
        deferred: acc.deferred + d.deferred,
      }),
      { questions: 0, answered: 0, premise_corrected: 0, deferred: 0 },
    );
    const insights: Insights = {
      totals,
      misconceptions: [
        { label: "The Moon makes its own light", count: 23, detail: "Earth Science · The Moon" },
        { label: "Heavier objects fall faster", count: 19, detail: "Physical Science · Gravity" },
        { label: "Plants get their food from the soil", count: 15, detail: "Life Science · Photosynthesis" },
        { label: "Seasons are caused by distance from the Sun", count: 12, detail: "Earth Science · Seasons" },
        { label: "Moon phases are caused by Earth's shadow", count: 9, detail: "Earth Science · The Moon" },
      ],
      deferred_topics: [
        { label: "Earthquakes and plate tectonics", count: 14, detail: "Nearest: The Rock Cycle" },
        { label: "Nuclear energy", count: 9, detail: "Nearest: Forms of Energy" },
        { label: "Human digestion", count: 7, detail: "Not in any textbook" },
        { label: "Volcanoes", count: 6, detail: "Nearest: The Rock Cycle" },
        { label: "Unrelated subjects (finance, coding)", count: 4, detail: "Far out-of-syllabus" },
      ],
      outcomes_by_day: series,
    };
    return json(insights);
  }),

  /* system */
  http.get(u("system/health/"), async ({ request }) => {
    await latency(60, 120);
    const g = guard(request, ["researcher"]);
    if (g.error) return g.error;
    const db = getDb();
    const now = Date.now();
    const active = db.runs.filter((r) => {
      const s = runState(r, now).status;
      return s === "queued" || s === "running";
    });
    const running = active.find((r) => runState(r, now).status === "running");
    const waiting = active.filter((r) => r !== running);
    const exp = db.experiments.find((e) => e.status === "running");
    const health: SystemHealth = {
      mock: true,
      database: { status: "ok", engine: "PostgreSQL 17 (simulated)", latency_ms: 2, size_mb: 184 },
      worker: { status: "online", last_heartbeat: iso(now - 3000), concurrency: 1 },
      llm_server: { status: "not_started", model: null, base_url: "http://localhost:8080", tokens_per_second: null },
      gpu: { name: "NVIDIA GeForce RTX 3050 Ti Laptop GPU", vram_total_mb: 4096, vram_used_mb: running ? running.peak_vram_mb : 312 },
      queue: {
        running: running
          ? { id: running.id, kind: "question", label: running.question_text, enqueued_at: iso(running.created_ms), priority: "high" }
          : exp
            ? { id: exp.id, kind: "experiment_batch", label: `${exp.name} · next batch of 20 items`, enqueued_at: iso(now - 40_000), priority: "normal" }
            : null,
        waiting: [
          ...waiting.map((r) => ({ id: r.id, kind: "question" as const, label: r.question_text, enqueued_at: iso(r.created_ms), priority: "high" as const })),
          ...(exp && running
            ? [{ id: exp.id, kind: "experiment_batch" as const, label: `${exp.name} · next batch of 20 items`, enqueued_at: iso(now - 40_000), priority: "normal" as const }]
            : []),
        ],
      },
      // The mock pipeline has no generator, so there is nothing measured to show.
      performance: { pilot: null, recent_runs: null },
    };
    return json(health);
  }),

  /* mock-only utility */
  http.post(u("mock/reset/"), async () => {
    resetDb();
    seedActivity();
    return json({ ok: true });
  }),
];

