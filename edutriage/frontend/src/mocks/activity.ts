/**
 * Seeds past tutor activity (conversations, finished runs, teacher reviews) so the
 * history, review queue and insights screens have realistic content on first load.
 */
import { getDb, iso, nextId, save } from "./db";
import { planRun } from "./pipeline";

const HOUR = 3600_000;
const DAY = 24 * HOUR;

function pastRun(question: string, textbookId: number, scope: number, userId: number | null, atMs: number) {
  const db = getDb();
  const savedFree = db.gpuFreeAt;
  const run = planRun({
    question,
    textbookId,
    scope,
    systemKey: "edutriage",
    systemName: "EduTriage",
    userId,
  });
  db.gpuFreeAt = savedFree;
  run.created_ms = atMs;
  run.start_ms = atMs + 300;
  run.response_id = nextId("response");
  db.runs.push(run);
  return run;
}

export function seedActivity() {
  const db = getDb();
  if (db.seq.activity) return;
  db.seq.activity = 1;
  const now = Date.now();
  const student = db.users.find((x) => x.role === "student")!;
  const byTitle = (t: string) => db.textbooks.find((x) => x.title === t)!.id;

  const convo = (textbook: string, scope: number, atMs: number, questions: [string, number][]) => {
    const textbookId = byTitle(textbook);
    const id = nextId("conversation");
    db.conversations.push({
      id,
      user_id: student.id,
      textbook_id: textbookId,
      scope_max_chapter: scope,
      created_at: iso(atMs),
      updated_at: iso(atMs + questions[questions.length - 1][1]),
    });
    const runs = questions.map(([q, offset]) => {
      const run = pastRun(q, textbookId, scope, student.id, atMs + offset);
      db.questions.push({ id: nextId("question"), conversation_id: id, text: q, created_at: iso(atMs + offset), run_id: run.id });
      return run;
    });
    return runs;
  };

  convo("Earth Science", 3, now - 3 * DAY, [
    ["Why does the Moon make its own light?", 0],
    ["What causes the seasons on Earth?", 4 * 60_000],
  ]);
  convo("Life Science", 2, now - 2 * DAY, [["Why do plants need sunlight?", 0]]);
  const physics = convo("Physical Science", 2, now - 1 * DAY, [
    ["Why do heavier objects fall faster?", 0],
    ["How does a nuclear reactor work?", 6 * 60_000],
  ]);

  const review = (
    runId: string,
    reason: "deferred" | "flagged",
    name: string,
    grade: number | null,
    note: string | null,
    atMs: number,
    status: "open" | "answered" | "dismissed" = "open",
    answer: string | null = null,
  ) => {
    db.reviews.push({
      id: nextId("review"),
      run_id: runId,
      status,
      reason,
      student_name: name,
      student_grade: grade,
      student_note: note,
      created_at: iso(atMs),
      resolved_at: status === "open" ? null : iso(atMs + 3 * HOUR),
      teacher_answer: answer,
    });
  };

  review(physics[1].id, "deferred", student.display_name, 7, "We talked about this in class but I can't find it in the book.", now - 1 * DAY + 7 * 60_000);
  const eq = pastRun("What causes earthquakes?", byTitle("Earth Science"), 3, null, now - 5 * HOUR);
  review(eq.id, "deferred", "Student B", 6, null, now - 5 * HOUR + 60_000);
  const sm = pastRun("How does the stock market work?", byTitle("Life Science"), 3, null, now - 1.2 * DAY);
  review(sm.id, "deferred", "Student C", 8, "Is this something we will learn later?", now - 1.2 * DAY + 60_000);
  const circ = pastRun("What is the difference between series and parallel circuits?", byTitle("Physical Science"), 3, null, now - 2 * HOUR);
  db.feedback[circ.id] = { helpful: false, flagged: true };
  review(circ.id, "flagged", "Student C", 8, "The answer was hard to understand.", now - 2 * HOUR + 60_000);
  const volc = pastRun("How do volcanoes form?", byTitle("Earth Science"), 3, null, now - 3 * DAY);
  review(
    volc.id,
    "deferred",
    "Student B",
    6,
    null,
    now - 3 * DAY + 60_000,
    "answered",
    "Volcanoes aren't in our textbook yet. In short: they form where melted rock called magma rises through cracks in Earth's crust. We'll connect this to the rock cycle in Chapter 3. Igneous rock forms when that magma cools.",
  );
  const fr = pastRun("What is the capital of France?", byTitle("Earth Science"), 3, null, now - 4 * DAY);
  review(fr.id, "deferred", "Student D", 6, null, now - 4 * DAY + 60_000, "dismissed");

  save();
}
