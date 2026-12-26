// The review API, independent of Netlify so it can be tested with in-memory stores.
//
// `content` holds the exported questions and passages (read only here):
//   tasks                 { exported_at, tasks: [{ id, title, kind, labels, campaign_sha256, items: [ids] }] }
//   items/<task>          { "<id>": item }
//   corpus                [{ book, lesson, text }]
// `reviews` holds what people do on the site:
//   reviewers/<id>        { id, name, email, ranges, active, code_sha256, created_at }
//   codes/<sha256>        { id }
//   reviews/<id>/<task>/<item>   one review

import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { RuleError, assignedItems, checkedRange, reviewLabels } from "./rules.mjs";
import { buildIndex, search } from "./search.mjs";

const EXPORT_PAGE = 100;
const MAX_BODY = 64 * 1024;

const sha256 = (value) => createHash("sha256").update(value).digest("hex");
const sameSecret = (a, b) => timingSafeEqual(Buffer.from(sha256(a), "hex"), Buffer.from(sha256(b), "hex"));

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
  });

async function readBody(request) {
  const raw = await request.text();
  if (raw.length > MAX_BODY) throw new HttpError(413, "The review is too long.");
  try {
    const value = JSON.parse(raw);
    if (value && typeof value === "object" && !Array.isArray(value)) return value;
  } catch {
    // Reported below.
  }
  throw new HttpError(400, "The request could not be read.");
}

/**
 * Make a new app for every request, with stores made for that request: a store carries its request's
 * access token, which expires in about a minute. Only `cache` (questions and search index) may be kept.
 */
export function createApp({ content, reviews, adminKey, now = () => new Date(), cache = new Map() }) {
  /** Exported content never changes while a version is live, so one read per instance is enough. */
  const cached = (key, load) => {
    if (!cache.has(key)) {
      const pending = load().catch((error) => {
        cache.delete(key);
        throw error;
      });
      cache.set(key, pending);
    }
    return cache.get(key);
  };
  const required = async (key) => {
    const value = await content.get(key, { type: "json" });
    if (value === null || value === undefined) throw new HttpError(503, "The questions are not uploaded yet.");
    return value;
  };
  const taskList = async () => (await cached("tasks", () => required("tasks"))).tasks;
  const items = (task) => cached(`items/${task.id}`, () => required(`items/${task.id}`));
  const index = () => cached("corpus", async () => buildIndex(await required("corpus")));

  const bearer = (request) => (request.headers.get("authorization") ?? "").replace(/^Bearer\s+/i, "").trim();

  async function reviewerFor(request) {
    const code = bearer(request);
    const link = code ? await reviews.get(`codes/${sha256(code)}`, { type: "json" }) : null;
    const reviewer = link ? await reviews.get(`reviewers/${link.id}`, { type: "json" }) : null;
    if (!reviewer || !reviewer.active || reviewer.code_sha256 !== sha256(code)) {
      throw new HttpError(401, "This review link does not work. Ask the researcher for a new one.");
    }
    return reviewer;
  }

  function requireAdmin(request) {
    const key = bearer(request);
    if (!adminKey) throw new HttpError(503, "The admin key is not set up.");
    if (!key || !sameSecret(key, adminKey)) throw new HttpError(401, "The admin key is not right.");
  }

  async function doneItems(reviewerId, taskId) {
    const prefix = `reviews/${reviewerId}/${taskId}/`;
    const { blobs } = await reviews.list({ prefix });
    return blobs.map((blob) => Number(blob.key.slice(prefix.length)));
  }

  async function assigned(reviewer, taskId, itemId) {
    const task = (await taskList()).find((candidate) => candidate.id === Number(taskId));
    const id = Number(itemId);
    if (!task || !assignedItems(task, reviewer.ranges[task.id]).includes(id)) {
      throw new HttpError(404, "This question is not in your list.");
    }
    const item = (await items(task))[id];
    if (!item) throw new HttpError(404, "This question is missing.");
    return { task, id, item };
  }

  // --- reviewer ---------------------------------------------------------------

  async function me(request) {
    const reviewer = await reviewerFor(request);
    const tasks = [];
    for (const task of await taskList()) {
      const mine = assignedItems(task, reviewer.ranges[task.id]);
      if (!mine.length) continue;
      const own = new Set(mine);
      const done = (await doneItems(reviewer.id, task.id)).filter((id) => own.has(id));
      tasks.push({ id: task.id, title: task.title, kind: task.kind, labels: task.labels, items: mine, done });
    }
    return json({ name: reviewer.name, tasks });
  }

  async function getItem(request, url) {
    const reviewer = await reviewerFor(request);
    const { task, id, item } = await assigned(reviewer, url.searchParams.get("task"), url.searchParams.get("id"));
    const { fingerprint, ...shown } = item;
    const saved = await reviews.get(`reviews/${reviewer.id}/${task.id}/${id}`, { type: "json" });
    return json({ item: { id, ...shown }, review: saved ? { labels: saved.labels, comment: saved.comment } : null });
  }

  async function saveReview(request) {
    const reviewer = await reviewerFor(request);
    const body = await readBody(request);
    const { task, id, item } = await assigned(reviewer, body.task, body.item);
    const labels = reviewLabels(task, item, body.labels);
    const key = `reviews/${reviewer.id}/${task.id}/${id}`;
    const before = await reviews.get(key, { type: "json" });
    const spent = Number.isFinite(body.time_spent_ms) ? Math.max(0, Math.round(body.time_spent_ms)) : 0;
    const at = now().toISOString();
    await reviews.setJSON(key, {
      item_id: id,
      item_fingerprint: item.fingerprint,
      labels,
      comment: typeof body.comment === "string" ? body.comment.trim().slice(0, 5000) : "",
      // A corrected review keeps its first date and adds up the time.
      time_spent_ms: Math.min((before?.time_spent_ms ?? 0) + Math.min(spent, 3_600_000), 86_400_000),
      created_at: before?.created_at ?? at,
      updated_at: at,
    });
    return json({ saved: true, id });
  }

  async function findPassages(request, url) {
    await reviewerFor(request);
    const query = (url.searchParams.get("q") ?? "").slice(0, 500);
    return json(search(await index(), query, 10));
  }

  // --- admin ------------------------------------------------------------------

  async function allReviewers() {
    const { blobs } = await reviews.list({ prefix: "reviewers/" });
    const rows = await Promise.all(blobs.map((blob) => reviews.get(blob.key, { type: "json" })));
    return rows.filter(Boolean).sort((a, b) => a.created_at.localeCompare(b.created_at));
  }

  const publicReviewer = ({ code_sha256, ...reviewer }) => reviewer;

  async function overview(request) {
    requireAdmin(request);
    const tasks = await taskList();
    const reviewers = [];
    for (const reviewer of await allReviewers()) {
      const progress = {};
      for (const task of tasks) {
        const own = new Set(assignedItems(task, reviewer.ranges[task.id]));
        const done = await doneItems(reviewer.id, task.id);
        progress[task.id] = { assigned: own.size, done: done.filter((id) => own.has(id)).length, saved: done.length };
      }
      reviewers.push({ ...publicReviewer(reviewer), progress });
    }
    return json({
      tasks: tasks.map(({ items: ids, ...task }) => ({ ...task, total: ids.length })),
      reviewers,
    });
  }

  const newCode = () => randomBytes(24).toString("base64url");

  async function checkedRanges(input) {
    const ranges = {};
    for (const task of await taskList()) ranges[task.id] = checkedRange(task, input?.[task.id]);
    if (Object.values(ranges).every((range) => range === null)) {
      throw new HttpError(400, "Give the reviewer at least one list.");
    }
    return ranges;
  }

  async function addReviewer(request) {
    requireAdmin(request);
    const body = await readBody(request);
    const name = String(body.name ?? "").trim();
    const email = String(body.email ?? "").trim().toLowerCase();
    if (!name || name.length > 80) throw new HttpError(400, "Write the reviewer's name.");
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || email.length > 254) {
      throw new HttpError(400, "Write the reviewer's email address.");
    }
    if ((await allReviewers()).some((reviewer) => reviewer.email === email)) {
      throw new HttpError(409, "This email address already has a reviewer.");
    }
    const ranges = await checkedRanges(body.ranges);
    const code = newCode();
    const id = randomBytes(6).toString("hex");
    const reviewer = { id, name, email, ranges, active: true, code_sha256: sha256(code), created_at: now().toISOString() };
    await reviews.setJSON(`reviewers/${id}`, reviewer);
    await reviews.setJSON(`codes/${reviewer.code_sha256}`, { id });
    return json({ reviewer: publicReviewer(reviewer), code }, 201);
  }

  async function changeReviewer(request) {
    requireAdmin(request);
    const body = await readBody(request);
    const id = /^[0-9a-f]{12}$/.test(body.id) ? body.id : "";
    const reviewer = id ? await reviews.get(`reviewers/${id}`, { type: "json" }) : null;
    if (!reviewer) throw new HttpError(404, "There is no such reviewer.");
    if (body.ranges !== undefined) reviewer.ranges = await checkedRanges(body.ranges);
    if (typeof body.active === "boolean") reviewer.active = body.active;
    let code = null;
    const old = reviewer.code_sha256;
    if (body.new_link === true) {
      code = newCode();
      reviewer.code_sha256 = sha256(code);
      await reviews.setJSON(`codes/${reviewer.code_sha256}`, { id });
    }
    await reviews.setJSON(`reviewers/${id}`, reviewer);
    if (code) await reviews.delete(`codes/${old}`);
    return json({ reviewer: publicReviewer(reviewer), code });
  }

  async function exportReviews(request, url) {
    requireAdmin(request);
    const task = (await taskList()).find((candidate) => candidate.id === Number(url.searchParams.get("task")));
    const id = url.searchParams.get("reviewer") ?? "";
    const reviewer = /^[0-9a-f]{12}$/.test(id) ? await reviews.get(`reviewers/${id}`, { type: "json" }) : null;
    if (!task || !reviewer) throw new HttpError(404, "There is no such reviewer or list.");
    const offset = Math.max(0, Number.parseInt(url.searchParams.get("offset") ?? "0", 10) || 0);
    const ids = (await doneItems(reviewer.id, task.id)).sort((a, b) => a - b);
    const rows = await Promise.all(
      ids.slice(offset, offset + EXPORT_PAGE).map((item) => reviews.get(`reviews/${reviewer.id}/${task.id}/${item}`, { type: "json" })),
    );
    return json({
      kind: "edutriage_online_reviews_v1",
      task_id: task.id,
      campaign_sha256: task.campaign_sha256,
      reviewer: { name: reviewer.name, email: reviewer.email },
      total: ids.length,
      next: offset + EXPORT_PAGE < ids.length ? offset + EXPORT_PAGE : null,
      rows: rows.filter(Boolean),
    });
  }

  const routes = {
    "GET /api/me": me,
    "GET /api/item": getItem,
    "PUT /api/review": saveReview,
    "GET /api/search": findPassages,
    "GET /api/admin/overview": overview,
    "POST /api/admin/reviewers": addReviewer,
    "PATCH /api/admin/reviewers": changeReviewer,
    "GET /api/admin/export": exportReviews,
  };

  return async function handle(request) {
    const url = new URL(request.url);
    const route = routes[`${request.method} ${url.pathname.replace(/\/$/, "")}`];
    if (!route) return json({ error: "Not found." }, 404);
    try {
      return await route(request, url);
    } catch (error) {
      if (error instanceof HttpError) return json({ error: error.message }, error.status);
      if (error instanceof RuleError) return json({ error: error.message }, 400);
      console.error(error);
      return json({ error: "Something went wrong on the server. Everything already saved is safe. Please try again." }, 500);
    }
  };
}
