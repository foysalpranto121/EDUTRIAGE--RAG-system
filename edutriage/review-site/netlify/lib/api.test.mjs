// The real Netlify entry point against a fake storage service. Netlify keeps a function in memory
// between requests but gives each request its own storage token, which expires in about a minute.
// (This file is not in netlify/functions because every file there is deployed as a function.)

import assert from "node:assert/strict";
import { test } from "node:test";

const TASKS = {
  tasks: [{ id: 5, title: "Quick", kind: "choice", labels: ["Yes", "No"], campaign_sha256: null, items: [21] }],
};
const saved = new Map([
  ["/site/site:review-content/tasks", JSON.stringify(TASKS)],
  ["/site/site:review-content/items/5", JSON.stringify({ 21: { fingerprint: "f21", question: "Q21" } })],
]);
const calls = [];
let validToken = "";

const storage = async (input, options = {}) => {
  const url = new URL(input);
  if (new Headers(options.headers).get("authorization") !== `Bearer ${validToken}`) {
    return new Response("Failed to decode token: Token expired", { status: 401 });
  }
  const method = (options.method ?? "get").toLowerCase();
  const path = decodeURIComponent(url.pathname);
  calls.push(`${method} ${path}`);
  if (method === "put") {
    saved.set(path, String(options.body));
    return new Response(null, { status: 200 });
  }
  if (url.searchParams.has("prefix")) {
    const start = `${path}/`;
    const keys = [...saved.keys()].filter((key) => key.startsWith(start + url.searchParams.get("prefix")));
    return Response.json({ blobs: keys.map((key) => ({ key: key.slice(start.length), etag: "e" })), directories: [] });
  }
  return saved.has(path) ? new Response(saved.get(path)) : new Response(null, { status: 404 });
};

const newRequest = (token) => {
  validToken = token; // every earlier token has expired
  const context = { siteID: "site", token, edgeURL: "https://edge.test", uncachedEdgeURL: "https://uncached.test" };
  globalThis.netlifyBlobsContext = Buffer.from(JSON.stringify(context)).toString("base64");
};

test("a function that stays in memory uses each request's own storage token", async () => {
  process.env.REVIEW_ADMIN_KEY = "admin-key";
  globalThis.fetch = storage;
  const { default: handler } = await import("../functions/api.mjs");
  const call = async (token, method, path, key, body) => {
    newRequest(token);
    const response = await handler(
      new Request(`https://site.test${path}`, {
        method,
        headers: { authorization: `Bearer ${key}` },
        body: body && JSON.stringify(body),
      }),
    );
    return { status: response.status, body: await response.json() };
  };

  assert.equal((await call("t1", "GET", "/api/admin/overview", "admin-key")).status, 200);
  assert.equal((await call("t2", "GET", "/api/admin/overview", "admin-key")).status, 200);
  const reviewer = { name: "Reviewer", email: "r@example.com", ranges: { 5: [1, 1] } };
  const added = await call("t3", "POST", "/api/admin/reviewers", "admin-key", reviewer);
  assert.equal(added.status, 201);
  const code = added.body.code;
  assert.equal((await call("t4", "GET", "/api/item?task=5&id=21", code)).status, 200);
  const review = { task: 5, item: 21, labels: { label: "Yes" }, time_spent_ms: 10 };
  assert.equal((await call("t5", "PUT", "/api/review", code, review)).status, 200);
  const me = await call("t6", "GET", "/api/me", code);
  assert.deepEqual(me.body.tasks[0].done, [21]);

  // The questions themselves are still read only once.
  const reads = (name) => calls.filter((entry) => entry === `get /site/site:review-content/${name}`).length;
  assert.deepEqual([reads("tasks"), reads("items/5")], [1, 1]);
});
