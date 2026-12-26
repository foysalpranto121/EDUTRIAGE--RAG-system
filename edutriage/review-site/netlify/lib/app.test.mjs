import assert from "node:assert/strict";
import { test } from "node:test";
import { createApp } from "./app.mjs";
import { buildIndex, search } from "./search.mjs";

const memoryStore = (initial = {}) => {
  const data = new Map(Object.entries(initial).map(([key, value]) => [key, JSON.stringify(value)]));
  return {
    data,
    get: async (key) => (data.has(key) ? JSON.parse(data.get(key)) : null),
    setJSON: async (key, value) => void data.set(key, JSON.stringify(value)),
    delete: async (key) => void data.delete(key),
    list: async ({ prefix }) => ({
      blobs: [...data.keys()].filter((key) => key.startsWith(prefix)).map((key) => ({ key })),
    }),
  };
};

const base = { options: [], gold_option: "", false_premise_statement: "", scope_max_chapter_id: 7, evidence: [] };
const CONTENT = {
  tasks: {
    tasks: [
      { id: 8, title: "Main", kind: "review", labels: [], campaign_sha256: "c8", items: [11, 12, 13] },
      { id: 5, title: "Quick", kind: "choice", labels: ["Out of syllabus", "Unclear"], campaign_sha256: null, items: [21] },
    ],
  },
  "items/8": {
    11: { ...base, fingerprint: "f11", slice: "S1", question: "Q11", options: ["iron", "wood"], gold_answer: "iron", gold_option: "A" },
    12: { ...base, fingerprint: "f12", slice: "S3", question: "Q12", gold_answer: "It is not true.", false_premise_statement: "X" },
    13: { ...base, fingerprint: "f13", slice: "S4", question: "Q13", gold_answer: "fungi" },
  },
  "items/5": { 21: { fingerprint: "f21", question: "Q21" } },
  corpus: [
    { book: "TQA", lesson: "Rivers", text: "Rivers carry sediment." },
    { book: "SciQ", lesson: "Metals", text: "Iron is a metal." },
  ],
};

const setup = () => {
  const reviews = memoryStore();
  const app = createApp({ content: memoryStore(CONTENT), reviews, adminKey: "admin-key" });
  const call = async (method, path, { key, body } = {}) => {
    const response = await app(
      new Request(`https://site.test${path}`, {
        method,
        headers: key ? { authorization: `Bearer ${key}` } : {},
        body: body === undefined ? undefined : JSON.stringify(body),
      }),
    );
    return { status: response.status, body: await response.json() };
  };
  const add = (extra = {}) =>
    call("POST", "/api/admin/reviewers", {
      key: "admin-key",
      body: { name: "Reviewer", email: "r@example.com", ranges: { 8: [1, 3], 5: [1, 1] }, ...extra },
    });
  return { reviews, call, add };
};

const approve = (extra) => ({
  decision: "approve",
  slice: "S1",
  gold_answer: "iron",
  evidence_verified: true,
  scope_verified: true,
  rationale: "S1 says so.",
  ...extra,
});

test("nothing is served without a valid key", async () => {
  const { call } = setup();
  const reads = ["/api/me", "/api/item?task=8&id=11", "/api/search?q=iron", "/api/admin/overview", "/api/admin/export?task=8&reviewer=x"];
  for (const path of reads) {
    assert.equal((await call("GET", path)).status, 401, path);
    assert.equal((await call("GET", path, { key: "wrong" })).status, 401, path);
  }
  assert.equal((await call("PUT", "/api/review", { body: {} })).status, 401);
  assert.equal((await call("POST", "/api/admin/reviewers", { key: "wrong", body: {} })).status, 401);
  assert.equal((await call("PATCH", "/api/admin/reviewers", { key: "wrong", body: {} })).status, 401);
});

test("a reviewer link opens only the assigned questions, and is not an admin key", async () => {
  const { call, add } = setup();
  const { body, status } = await add({ ranges: { 8: [2, 3], 5: null } });
  assert.equal(status, 201);
  assert.equal(body.reviewer.code_sha256, undefined);
  const me = await call("GET", "/api/me", { key: body.code });
  assert.deepEqual(me.body.tasks.map((task) => [task.id, task.items]), [[8, [12, 13]]]);
  assert.equal((await call("GET", "/api/item?task=8&id=11", { key: body.code })).status, 404);
  assert.equal((await call("GET", "/api/item?task=5&id=21", { key: body.code })).status, 404);
  const item = await call("GET", "/api/item?task=8&id=12", { key: body.code });
  assert.equal(item.body.item.question, "Q12");
  assert.equal(item.body.item.fingerprint, undefined);
  assert.equal((await call("GET", "/api/admin/overview", { key: body.code })).status, 401);
});

test("reviews are checked, stored with the question fingerprint, and exported", async () => {
  const { call, add } = setup();
  const { code, reviewer } = (await add()).body;
  const put = (task, item, labels) =>
    call("PUT", "/api/review", { key: code, body: { task, item, labels, time_spent_ms: 1500 } });
  assert.equal((await put(8, 11, approve({ rationale: " " }))).status, 400);
  assert.equal((await put(8, 11, approve({ scope_verified: false }))).status, 400);
  assert.equal((await put(8, 11, approve({ gold_answer: "gold" }))).status, 400);
  assert.equal((await put(8, 11, approve({ slice: "constructor" }))).status, 400);
  const noPremise = approve({ slice: "S3", gold_answer: "No.", false_premise_statement: "" });
  assert.equal((await put(8, 12, noPremise)).status, 400);
  assert.equal((await put(5, 21, { label: "Maybe" })).status, 400);
  // An S3 approval needs the textbook's fact, not only the prepared "It is not true…" sentence.
  const denied = approve({ slice: "S3", gold_answer: "it is not true", false_premise_statement: "X" });
  assert.match((await put(8, 12, denied)).body.error, /true fact/);
  assert.equal((await put(8, 12, { ...denied, gold_answer: "It is not true. Y is the case." })).status, 200);

  assert.equal((await put(8, 11, approve({ gold_answer: "wood" }))).status, 200);
  assert.equal((await put(8, 13, approve({ slice: "S4", gold_answer: "ignored" }))).status, 200);
  assert.equal((await put(8, 12, { decision: "reject", rationale: "True statement.", slice: "S3" })).status, 200);
  assert.equal((await put(5, 21, { label: "Unclear" })).status, 200);

  const out = (await call("GET", `/api/admin/export?task=8&reviewer=${reviewer.id}`, { key: "admin-key" })).body;
  assert.equal(out.campaign_sha256, "c8");
  assert.equal(out.reviewer.email, "r@example.com");
  const saved = out.rows.map((row) => [row.item_id, row.item_fingerprint]);
  assert.deepEqual(saved, [[11, "f11"], [12, "f12"], [13, "f13"]]);
  assert.deepEqual(out.rows[0].labels, {
    decision: "approve",
    slice: "S1",
    is_answerable: true,
    has_false_premise: false,
    false_premise_statement: "",
    gold_answer: "wood",
    gold_option: "B",
    scope_max_chapter_id: 7,
    evidence_verified: true,
    scope_verified: true,
    rationale: "S1 says so.",
  });
  assert.deepEqual(out.rows[1].labels, { decision: "reject", rationale: "True statement." });
  assert.equal(out.rows[2].labels.is_answerable, false);
  assert.equal(out.rows[2].labels.gold_answer, "fungi");
});

test("a corrected review replaces the old one and keeps its first date", async () => {
  const { call, add } = setup();
  const { code, reviewer } = (await add()).body;
  const put = (labels) =>
    call("PUT", "/api/review", { key: code, body: { task: 8, item: 11, labels, time_spent_ms: 1000 } });
  const saved = async () =>
    (await call("GET", `/api/admin/export?task=8&reviewer=${reviewer.id}`, { key: "admin-key" })).body;
  await put(approve());
  const first = (await saved()).rows[0];
  await put({ decision: "reject", rationale: "Changed my mind." });
  const after = await saved();
  assert.equal(after.total, 1);
  assert.equal(after.rows[0].labels.decision, "reject");
  assert.equal(after.rows[0].created_at, first.created_at);
  assert.equal(after.rows[0].time_spent_ms, 2000);
  const me = await call("GET", "/api/me", { key: code });
  assert.deepEqual(me.body.tasks[0].done, [11]);
});

test("links can be replaced or switched off, and bad input is refused", async () => {
  const { call, add } = setup();
  const { code, reviewer } = (await add()).body;
  assert.equal((await add()).status, 409);
  assert.equal((await add({ email: "x" })).status, 400);
  assert.equal((await add({ email: "b@example.com", ranges: { 8: [1, 99] } })).status, 400);
  assert.equal((await add({ email: "b@example.com", ranges: {} })).status, 400);
  const change = (body) =>
    call("PATCH", "/api/admin/reviewers", { key: "admin-key", body: { id: reviewer.id, ...body } });
  const fresh = (await change({ new_link: true })).body.code;
  assert.equal((await call("GET", "/api/me", { key: code })).status, 401);
  assert.equal((await call("GET", "/api/me", { key: fresh })).status, 200);
  await change({ active: false });
  assert.equal((await call("GET", "/api/me", { key: fresh })).status, 401);
  const overview = await call("GET", "/api/admin/overview", { key: "admin-key" });
  assert.equal(overview.body.reviewers[0].active, false);
  assert.equal(JSON.stringify(overview.body).includes("code_sha256"), false);
});

test("search ranks passages by rare words and handles endings", () => {
  const index = buildIndex([
    { book: "a", lesson: "Rivers", text: "Rivers carry sediment to the sea." },
    { book: "a", lesson: "Volcano", text: "A volcano erupts magma." },
    { book: "a", lesson: "Sea", text: "The sea is salty." },
  ]);
  assert.equal(search(index, "Where do volcanoes erupt?").results[0].lesson, "Volcano");
  assert.equal(search(index, "sediment in a river").results[0].lesson, "Rivers");
  assert.deepEqual(search(index, "the of and").results, []);
});
