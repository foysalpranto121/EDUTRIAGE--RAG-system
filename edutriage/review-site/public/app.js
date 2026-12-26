import { h, keyFromLink, number, request, toast } from "./shared.js";

const TYPES = {
  S1: { name: "S1 · Direct answer", hint: "One passage gives the answer.", bn: "একটি লেখাতেই উত্তর আছে।" },
  S2: { name: "S2 · Two facts", hint: "You need two facts together.", bn: "দুটি তথ্য মেলাতে হয়।" },
  S3: { name: "S3 · False belief", hint: "The question believes something false.", bn: "প্রশ্নটি ভুল তথ্যকে সত্য ধরেছে।" },
  S4: { name: "S4 · Not in the textbook", hint: "The textbook does not cover it.", bn: "পাঠ্যবইয়ে উত্তর নেই।" },
};
const REJECT_REASONS = {
  all: ["It needs the answer choices.", "It has more than one correct answer.", "The question is unclear or broken."],
  S1: ["The passages do not support the answer."],
  S2: ["The passages do not support the answer."],
  S3: ["The statement is true, so it is not a false belief."],
  S4: ["The textbook can answer it: "],
};
const CHOICE_HELP = {
  "Out of syllabus": "A science textbook cannot answer it at all. · বিজ্ঞান বইয়ে এর উত্তর একদমই নেই।",
  "In syllabus": "The science course covers it, even a little. · বিজ্ঞান বইয়ে এর কিছুটা হলেও আছে।",
  Unclear: "You are not sure, or the question is broken. · নিশ্চিত নন, বা প্রশ্নটি ঠিকমতো লেখা নয়।",
};

const main = document.getElementById("main");
const key = keyFromLink(() => localStorage, "review-key");
const state = { tasks: [], task: null, id: null, item: null, draft: null, opened: 0, spent: 0, saving: false };
let loading = 0;

const call = (path, options) => request(path, { key, ...options });
const draftName = () => `draft:${state.task.id}:${state.id}`;
const store = {
  get: (name) => { try { return JSON.parse(localStorage.getItem(name)); } catch { return null; } },
  set: (name, value) => { try { localStorage.setItem(name, JSON.stringify(value)); } catch { /* Drafts are a convenience. */ } },
  remove: (name) => { try { localStorage.removeItem(name); } catch { /* Same. */ } },
};

// Only the time this tab is visible counts as review time.
const pause = () => { if (state.opened) { state.spent += Date.now() - state.opened; state.opened = 0; } };
document.addEventListener("visibilitychange", () => {
  if (document.hidden) pause();
  else if (state.item) state.opened = Date.now();
});

function message(title, text, action) {
  main.replaceChildren(h("div", { class: "card notice" }, h("h1", {}, title), h("p", {}, text), action));
}

function drawLists() {
  document.getElementById("lists").replaceChildren(
    ...(state.tasks.length < 2 ? [] : state.tasks.map((task) =>
      h("button", { type: "button", class: "tab", "aria-pressed": String(task === state.task), onclick: () => openTask(task) },
        task.title, h("span", { class: "muted" }, ` ${number(task.done.size)}/${number(task.items.length)}`)))),
  );
}

function openTask(task) {
  state.task = task;
  const next = task.items.find((id) => !task.done.has(id));
  open(next ?? task.items[0]);
}

/** The next question without a review after the current one, starting again from the top if needed. */
function nextOpen() {
  const { items, done } = state.task;
  const at = items.indexOf(state.id);
  return [...items.slice(at + 1), ...items.slice(0, at)].find((id) => !done.has(id));
}

async function open(id) {
  const ticket = ++loading;
  const task = state.task;
  pause();
  state.id = id;
  state.item = null;
  drawLists();
  main.setAttribute("aria-busy", "true");
  try {
    const data = await call(`/api/item?task=${task.id}&id=${id}`);
    if (ticket !== loading) return;
    state.item = data.item;
    state.saved = Boolean(data.review);
    state.draft = store.get(draftName()) ?? startDraft(data.item, data.review);
    state.spent = 0;
    state.opened = document.hidden ? 0 : Date.now();
    draw();
    window.scrollTo(0, 0);
  } catch (error) {
    if (ticket === loading) failed(error, () => open(id));
  } finally {
    if (ticket === loading) main.removeAttribute("aria-busy");
  }
}

function startDraft(item, review) {
  const labels = review?.labels ?? {};
  return {
    label: labels.label ?? "",
    decision: labels.decision ?? "",
    slice: labels.slice ?? item.slice,
    gold_answer: labels.gold_answer ?? item.gold_answer,
    false_premise_statement: labels.false_premise_statement || item.false_premise_statement || "",
    evidence_verified: labels.evidence_verified ?? false,
    scope_verified: labels.scope_verified ?? false,
    rationale: labels.rationale ?? "",
  };
}

const change = (values, redraw = false) => {
  Object.assign(state.draft, values);
  store.set(draftName(), state.draft);
  if (redraw) drawForm();
};

// --- the page ----------------------------------------------------------------

function draw() {
  const { task, item, id } = state;
  const at = task.items.indexOf(id);
  const goto = (index) => () => open(task.items[index]);
  main.replaceChildren(
    h("div", { class: "progress" },
      h("progress", { max: task.items.length, value: task.done.size, "aria-label": "Reviewed questions" }),
      h("span", {}, `Question ${number(at + 1)} of ${number(task.items.length)} · ${number(task.done.size)} reviewed`),
      h("span", { class: "spacer" }),
      h("button", { type: "button", class: "quiet", disabled: at === 0, onclick: goto(at - 1) }, "Previous"),
      h("button", { type: "button", class: "quiet", disabled: at === task.items.length - 1, onclick: goto(at + 1) }, "Next")),
    h("div", { class: task.kind === "choice" ? "single" : "columns" },
      h("div", { class: "stack" }, questionCard(task, item), task.kind === "choice" ? null : [passages(item), searchCard(item)]),
      h("form", { id: "form", class: "card stack", onsubmit: (event) => { event.preventDefault(); save(); } })),
  );
  drawForm();
}

function questionCard(task, item) {
  const type = TYPES[item.slice];
  return h("section", { class: "card stack", "aria-label": "Question" },
    type ? h("p", { class: "type", "data-type": item.slice }, h("strong", {}, type.name), ` ${type.hint} `, h("span", { lang: "bn" }, type.bn)) : null,
    h("h1", { class: "question" }, item.question),
    item.slice === "S3" ? h("p", {}, h("span", { class: "label" }, "The false statement"), item.false_premise_statement) : null,
    item.gold_answer ? h("p", {}, h("span", { class: "label" }, "Expected answer"), item.gold_answer) : null,
    item.options?.length ? h("details", {}, h("summary", {}, "Answer choices (students never see these)"),
      h("ol", { class: "choices" }, item.options.map((option) => h("li", {}, option)))) : null);
}

function passages(item) {
  const outside = item.slice === "S4";
  return h("section", { class: "card stack", "aria-label": "Source passages" },
    h("h2", {}, outside ? "Removed passages: where the question came from" : "Source passages"),
    outside ? h("p", { class: "muted" }, "Students cannot see these. Use them only to understand the question. ",
      h("span", { lang: "bn" }, "শিক্ষার্থীরা এগুলো দেখতে পায় না। শুধু প্রশ্নটি বুঝতে এগুলো পড়ুন।")) : null,
    item.evidence.map((text, index) => h("p", { class: "passage" }, h("b", {}, `P${index + 1}`), text)));
}

function searchCard(item) {
  const outside = item.slice === "S4";
  const input = h("input", { type: "search", id: "search", value: outside ? `${item.question} ${item.gold_answer}` : item.question });
  const results = h("div", { class: "stack", "aria-live": "polite" });
  const run = async (event) => {
    event?.preventDefault();
    results.replaceChildren(h("p", { class: "muted" }, "Searching…"));
    try {
      const found = await call(`/api/search?q=${encodeURIComponent(input.value)}`);
      if (state.item !== item) return;
      results.replaceChildren(...(found.results.length
        ? found.results.map((row, index) => h("p", { class: "passage" }, h("b", {}, `T${index + 1}`), highlight(row.text, found.terms)))
        : [h("p", { class: "muted" }, "Nothing found. Try other words.")]));
    } catch (error) {
      results.replaceChildren(h("p", { class: "bad" }, error.message));
    }
  };
  const box = h("section", { class: "card stack", "aria-label": "Textbook search" },
    h("h2", {}, "Search the textbook"),
    h("p", { class: "muted" }, outside
      ? "This is everything students can use. Can it answer the question? Try your own words too. "
      : "Optional. Look for more passages from the textbook. ",
    outside ? h("span", { lang: "bn" }, "শিক্ষার্থীরা শুধু এই লেখাগুলোই ব্যবহার করতে পারে। এখানে কি উত্তর আছে? নিজের শব্দ দিয়েও খুঁজুন।") : null),
    h("form", { class: "row", onsubmit: run }, h("label", { class: "hidden", for: "search" }, "Search words"), input, h("button", { type: "submit" }, "Search")),
    results);
  if (outside) run();
  return box;
}

function highlight(text, terms) {
  if (!terms.length) return text;
  const pattern = new RegExp(`\\b(${terms.join("|")})`, "gi");
  return text.split(pattern).map((part, index) => (index % 2 ? h("mark", {}, part) : part));
}

// --- the form ----------------------------------------------------------------

const check = (name, english, bangla) => {
  const { draft } = state;
  return h("label", { class: "check" },
    h("input", { type: "checkbox", checked: draft[name], onchange: (event) => change({ [name]: event.target.checked }) }),
    h("span", {}, english, " ", h("span", { lang: "bn" }, bangla)));
};
const area = (name, id, label, hint, rows = 2) => h("div", { class: "field" },
  h("label", { for: id }, label), hint ? h("p", { class: "muted" }, hint) : null,
  h("textarea", { id, rows: String(rows), oninput: (event) => change({ [name]: event.target.value }) }, state.draft[name]));

function drawForm() {
  const form = document.getElementById("form");
  const { task, item, draft } = state;
  const saveButton = h("button", { type: "submit", class: "primary", disabled: state.saving }, state.saving ? "Saving…" : state.saved ? "Save the change" : "Save and next");
  const foot = h("div", { class: "row" }, saveButton, h("span", { class: "muted keys" }, "Ctrl + Enter"));
  const status = state.saved ? h("p", { class: "saved" }, "You already reviewed this question. You can change it.") : null;

  if (task.kind === "choice") {
    form.replaceChildren(...[status, h("fieldset", { class: "stack" }, h("legend", {}, "Choose one"),
      task.labels.map((label) => h("label", { class: "check option" },
        h("input", { type: "radio", name: "label", value: label, checked: draft.label === label, onchange: () => change({ label }) }),
        h("span", {}, h("strong", {}, label), h("br"), CHOICE_HELP[label] ?? "")))), foot].filter(Boolean));
    return;
  }

  const decide = (decision, text) => h("button", { type: "button", class: `decide ${decision}`, "aria-pressed": String(draft.decision === decision), onclick: () => change({ decision }, true) }, text);
  const parts = [status, h("div", { class: "row" }, decide("approve", "Approve"), decide("reject", "Reject"))];

  if (draft.decision === "approve") {
    parts.push(h("div", { class: "field" }, h("label", { for: "slice" }, "Question type"),
      h("select", { id: "slice", onchange: (event) => change({ slice: event.target.value }, true) },
        Object.entries(TYPES).map(([value, type]) => h("option", { value, selected: value === draft.slice }, type.name)))));
    if (draft.slice === "S3") parts.push(area("false_premise_statement", "premise", "The false statement", null));
    if (draft.slice !== "S4") {
      parts.push(item.options.length
        ? h("fieldset", { class: "stack" }, h("legend", {}, "Correct answer"), h("p", { class: "muted" }, "Change it only if it is wrong. · ভুল হলে তবেই বদলান।"),
          item.options.map((option) => h("label", { class: "check" },
            h("input", { type: "radio", name: "answer", checked: draft.gold_answer.trim() === option.trim(), onchange: () => change({ gold_answer: option }) }), h("span", {}, option))))
        : area("gold_answer", "answer", "Correct answer", draft.slice === "S3"
          ? "Keep the sentence and add the true fact after it, from the passage. · বাক্যটি রাখুন, তার পরে লেখা থেকে সঠিক তথ্যটি যোগ করুন।"
          : "Change it only if it is wrong. · ভুল হলে তবেই বদলান।", draft.slice === "S3" ? 4 : 2));
    }
    parts.push(
      check("evidence_verified", "I checked the answer against the passages myself.", "আমি নিজে লেখাগুলো পড়ে উত্তর মিলিয়ে দেখেছি।"),
      draft.slice === "S4"
        ? check("scope_verified", "I searched the textbook and it cannot answer this question.", "আমি পাঠ্যবইয়ে খুঁজেছি, এর উত্তর সেখানে নেই।")
        : check("scope_verified", "I checked that the question type is right.", "প্রশ্নের ধরন ঠিক আছে কি না, আমি দেখেছি।"));
  }
  if (draft.decision) {
    if (draft.decision === "reject") {
      parts.push(h("div", { class: "chips" }, [...(REJECT_REASONS[item.slice] ?? []), ...REJECT_REASONS.all].map((reason) =>
        h("button", { type: "button", class: "chip", onclick: () => { change({ rationale: reason }, true); document.getElementById("reason").focus(); } }, reason.trim()))));
    }
    parts.push(area("rationale", "reason", "Your reason · কারণ", "Name the passage and what it shows. Example: “P1 says most DNA is in the nucleus.”", 3), foot);
  }
  form.replaceChildren(...parts.filter(Boolean));
}

async function save() {
  if (state.saving || !state.item) return;
  const { task, id, draft } = state;
  const name = draftName();
  if (task.kind === "review" && !draft.decision) return toast("Choose Approve or Reject.", "bad");
  pause();
  state.saving = true;
  drawForm();
  try {
    await call("/api/review", { method: "PUT", body: { task: task.id, item: id, labels: draft, time_spent_ms: state.spent } });
    store.remove(name);
    task.done.add(id);
    state.saving = false;
    toast("Saved");
    const next = nextOpen();
    if (next !== undefined) return open(next);
    finished();
  } catch (error) {
    state.saving = false;
    state.opened = Date.now();
    drawForm();
    if (error.status === 401) failed(error);
    else toast(error.message, "bad");
  }
}

function finished() {
  drawLists();
  const other = state.tasks.find((task) => task.items.some((id) => !task.done.has(id)));
  message("This list is finished", "Every question here has your review. Thank you! · এই তালিকার সব প্রশ্ন শেষ। ধন্যবাদ!",
    other ? h("button", { type: "button", class: "primary", onclick: () => openTask(other) }, `Continue with ${other.title}`)
      : h("button", { type: "button", onclick: () => open(state.task.items[0]) }, "Look at my reviews"));
}

function failed(error, retry) {
  if (error.status === 401) {
    message("This link does not work", "Open the personal link the researcher sent you, or ask for a new one. · গবেষকের পাঠানো লিংকটি খুলুন, অথবা নতুন লিংক চেয়ে নিন।");
  } else {
    message("The page could not load", error.message, retry ? h("button", { type: "button", class: "primary", onclick: retry }, "Try again") : null);
  }
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && document.getElementById("form")) {
    event.preventDefault();
    save();
  }
});
const help = document.getElementById("help");
document.getElementById("help-open").addEventListener("click", () => help.showModal());

async function start() {
  if (!key) {
    return message("Open your personal link", "This page opens only from the personal link the researcher sent you. · গবেষকের পাঠানো আপনার নিজের লিংকটি খুলুন।",
      h("p", { class: "muted" }, "Are you the researcher? ", h("a", { href: "/admin.html" }, "Go to the admin page")));
  }
  try {
    const me = await call("/api/me");
    document.getElementById("who").textContent = me.name;
    state.tasks = me.tasks.map((task) => ({ ...task, done: new Set(task.done) }));
    if (!state.tasks.length) return message("No questions yet", "The researcher has not given you any questions yet.");
    if (state.tasks.every((task) => !task.done.size) && !store.get("help-seen")) {
      store.set("help-seen", true);
      help.showModal();
    }
    openTask(state.tasks.find((task) => task.items.some((id) => !task.done.has(id))) ?? state.tasks[0]);
  } catch (error) {
    failed(error, start);
  }
}
start();
