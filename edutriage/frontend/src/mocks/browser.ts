import { setupWorker } from "msw/browser";
import { handlers } from "./handlers";
import { getDb } from "./db";
import { seedActivity } from "./activity";

export async function startMockApi() {
  getDb();
  seedActivity();
  const worker = setupWorker(...handlers);
  await worker.start({
    onUnhandledRequest: "bypass",
    quiet: true,
    serviceWorker: { url: "/mockServiceWorker.js" },
  });
}
