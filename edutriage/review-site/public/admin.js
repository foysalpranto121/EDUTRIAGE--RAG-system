import { h, keyFromLink, number, request, toast } from "./shared.js";

const main = document.getElementById("main");
let key = keyFromLink(() => sessionStorage, "admin-key");
let data = { tasks: [], reviewers: [] };
let editing = null;
let shown = null;

const call = (path, options) => request(path, { key, ...options });
const linkFor = (code) => `${location.origin}/#k=${code}`;

async function copy(text, done) {
  try {
    await navigator.clipboard.writeText(text);
    toast(done);
  } catch {
    toast("Copying was blocked. Select the text and copy it yourself.", "bad");
  }
}

function signIn(error) {
  const input = h("input", { type: "password", id: "key", autocomplete: "off", required: true });
  main.replaceChildren(h("form", { class: "card notice stack", onsubmit: (event) => { event.preventDefault(); key = input.value.trim().replace(/^.*#k=/, ""); load(); } },
    h("h1", {}, "Admin sign-in"), error ? h("p", { class: "bad" }, error) : null,
    h("label", { for: "key" }, "Paste your admin link or key"), input, h("button", { type: "submit", class: "primary" }, "Sign in")));
}

async function load() {
  if (!key) return signIn();
  try {
    data = await call("/api/admin/overview");
    try { sessionStorage.setItem("admin-key", key); } catch { /* Sign in again next time. */ }
    draw();
  } catch (error) {
    if (error.status === 401) return signIn(error.message);
    main.replaceChildren(h("div", { class: "card notice stack" }, h("h1", {}, "The page could not load"), h("p", {}, error.message),
      h("button", { type: "button", class: "primary", onclick: load }, "Try again")));
  }
}

/** How many questions of a list have at least two active reviewers. */
function covered(task) {
  const ranges = data.reviewers.filter((reviewer) => reviewer.active && reviewer.ranges[task.id]).map((reviewer) => reviewer.ranges[task.id]);
  let count = 0;
  for (let position = 1; position <= task.total; position += 1) {
    if (ranges.filter(([first, last]) => first <= position && position <= last).length >= 2) count += 1;
  }
  return count;
}

function draw() {
  main.replaceChildren(...[
    shown ? linkCard() : null,
    h("section", { class: "card stack" }, h("h1", {}, "Question lists"),
      h("p", { class: "muted" }, "Every question needs two different reviewers."),
      data.tasks.map((task) => {
        const count = covered(task);
        return h("p", {}, h("strong", {}, task.title), ` · ${number(task.total)} questions · `,
          h("span", { class: count === task.total ? "good" : "bad" }, `${number(count)} have two reviewers`));
      })),
    reviewerForm(),
    h("section", { class: "card stack" }, h("div", { class: "row" }, h("h1", {}, "Reviewers"), h("span", { class: "spacer" }),
      h("button", { type: "button", class: "quiet", onclick: load }, "Refresh")),
      data.reviewers.length ? data.reviewers.map(reviewerRow) : h("p", { class: "muted" }, "No reviewers yet. Add the first one above.")),
  ].filter(Boolean));
}

function linkCard() {
  const link = linkFor(shown.code);
  const note = `Hi ${shown.name}, this is your personal EduTriage review link. Please do not share it.\n\n${link}\n\nYour work saves after every question, and you can continue later from the same link.`;
  return h("section", { class: "card stack highlight" }, h("h1", {}, `Link for ${shown.name}`),
    h("p", {}, "Copy it now. It is shown only once; you can make a new one later."),
    h("input", { type: "text", readOnly: true, value: link, "aria-label": "Personal link", onfocus: (event) => event.target.select() }),
    h("div", { class: "row" }, h("button", { type: "button", class: "primary", onclick: () => copy(link, "Link copied") }, "Copy link"),
      h("button", { type: "button", onclick: () => copy(note, "Message copied") }, "Copy message with link"),
      h("button", { type: "button", class: "quiet", onclick: () => { shown = null; draw(); } }, "Done")));
}

function reviewerForm() {
  const name = h("input", { type: "text", id: "name", required: true, maxLength: 80, value: editing?.name ?? "", disabled: Boolean(editing) });
  const email = h("input", { type: "email", id: "email", required: true, value: editing?.email ?? "", disabled: Boolean(editing) });
  const lists = data.tasks.map((task) => {
    const range = editing ? editing.ranges[task.id] : [1, task.total];
    const use = h("input", { type: "checkbox", checked: Boolean(range) });
    const field = (label, value) => h("input", { type: "number", min: "1", max: String(task.total), value: String(value), "aria-label": `${task.title}, ${label} question` });
    const first = field("first", range?.[0] ?? 1);
    const last = field("last", range?.[1] ?? task.total);
    return { task, use, first, last };
  });
  const submit = async (event) => {
    event.preventDefault();
    const ranges = Object.fromEntries(lists.map(({ task, use, first, last }) => [task.id, use.checked ? [Number(first.value), Number(last.value)] : null]));
    try {
      if (editing) {
        await call("/api/admin/reviewers", { method: "PATCH", body: { id: editing.id, ranges } });
        editing = null;
        toast("Saved");
      } else {
        const result = await call("/api/admin/reviewers", { method: "POST", body: { name: name.value, email: email.value, ranges } });
        shown = { name: result.reviewer.name, code: result.code };
      }
      await load();
      window.scrollTo(0, 0);
    } catch (error) {
      toast(error.message, "bad");
    }
  };
  return h("form", { class: "card stack", onsubmit: submit }, h("h1", {}, editing ? `Change the questions for ${editing.name}` : "Add a reviewer"),
    h("div", { class: "pair" }, h("div", { class: "field" }, h("label", { for: "name" }, "Name"), name),
      h("div", { class: "field" }, h("label", { for: "email" }, "Email"), email)),
    lists.map(({ task, use, first, last }) => h("div", { class: "row" }, h("label", { class: "check" }, use, h("span", {}, task.title)),
      h("span", { class: "range" }, "questions ", first, " to ", last))),
    h("div", { class: "row" }, h("button", { type: "submit", class: "primary" }, editing ? "Save" : "Add and get the link"),
      editing ? h("button", { type: "button", class: "quiet", onclick: () => { editing = null; draw(); } }, "Cancel") : null));
}

function reviewerRow(reviewer) {
  const update = async (body, done) => {
    try {
      const result = await call("/api/admin/reviewers", { method: "PATCH", body: { id: reviewer.id, ...body } });
      if (result.code) shown = { name: reviewer.name, code: result.code };
      toast(done);
      await load();
      if (result.code) window.scrollTo(0, 0);
    } catch (error) {
      toast(error.message, "bad");
    }
  };
  return h("div", { class: "reviewer" },
    h("p", {}, h("strong", {}, reviewer.name), h("span", { class: "muted" }, ` ${reviewer.email}`), reviewer.active ? null : h("span", { class: "bad" }, " · link switched off")),
    data.tasks.map((task) => {
      const range = reviewer.ranges[task.id];
      const progress = reviewer.progress[task.id];
      if (!range && !progress.saved) return null;
      return h("div", { class: "row" }, h("progress", { max: Math.max(progress.assigned, 1), value: progress.done, "aria-label": `${task.title} progress` }),
        h("span", {}, `${task.title}: ${number(progress.done)} of ${number(progress.assigned)} done${range ? ` (questions ${number(range[0])} to ${number(range[1])})` : ""}`),
        progress.saved ? h("button", { type: "button", class: "quiet", onclick: () => download(reviewer, task) }, "Download reviews") : null);
    }),
    h("div", { class: "row" },
      h("button", { type: "button", class: "quiet", onclick: () => { editing = reviewer; draw(); } }, "Change questions"),
      h("button", { type: "button", class: "quiet", onclick: () => confirm(`Make a new link for ${reviewer.name}? The old link stops working. Saved reviews stay.`) && update({ new_link: true }, "New link ready") }, "New link"),
      h("button", { type: "button", class: "quiet", onclick: () => update({ active: !reviewer.active }, reviewer.active ? "Link switched off" : "Link switched on") }, reviewer.active ? "Switch link off" : "Switch link on")));
}

async function download(reviewer, task) {
  try {
    let file = null;
    for (let offset = 0; offset !== null;) {
      const page = await call(`/api/admin/export?task=${task.id}&reviewer=${reviewer.id}&offset=${offset}`);
      offset = page.next;
      file = file ? { ...file, rows: [...file.rows, ...page.rows] } : page;
    }
    const { next, ...content } = file;
    content.exported_at = new Date().toISOString();
    const url = URL.createObjectURL(new Blob([JSON.stringify(content)], { type: "application/json" }));
    const name = reviewer.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || reviewer.id;
    h("a", { href: url, download: `edutriage-task${task.id}-${name}.json` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (error) {
    toast(error.message, "bad");
  }
}

load();
