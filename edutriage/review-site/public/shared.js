/** Small helpers shared by the reviewer page and the admin page. Text always goes in as text, never as HTML. */

export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (key in node && key !== "list" && typeof value !== "string") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(3).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

export const number = (value) => Number(value).toLocaleString("en-US");

export async function request(path, { key, method = "GET", body } = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: { Authorization: `Bearer ${key}`, ...(body ? { "Content-Type": "application/json" } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("No connection. Check your internet and try again.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.error ?? "Something went wrong. Please try again.");
    error.status = response.status;
    throw error;
  }
  return data;
}

const LINK_KEY = /^#k=([\w-]+)$/;

// Pasting a personal link into a tab that already shows this page changes only the part after "#",
// so the browser does not load the page again by itself.
addEventListener("hashchange", () => {
  if (LINK_KEY.test(location.hash)) location.reload();
});

/** The secret after "#k=" in a personal link. It is stored, then taken out of the address bar. */
export function keyFromLink(storage, name) {
  const match = LINK_KEY.exec(location.hash);
  if (match) {
    history.replaceState(null, "", location.pathname);
    try {
      storage().setItem(name, match[1]);
    } catch {
      // Private windows may refuse storage; the key still works until the page closes.
    }
    return match[1];
  }
  try {
    return storage().getItem(name) ?? "";
  } catch {
    return "";
  }
}

let toastTimer;
export function toast(message, tone = "ok") {
  const box = document.getElementById("toast");
  box.textContent = message;
  box.dataset.tone = tone;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.hidden = true), tone === "bad" ? 7000 : 2200);
}
