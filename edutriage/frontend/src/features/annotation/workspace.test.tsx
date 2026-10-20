import { describe, expect, it } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import WorkspacePage from "@/features/annotation/WorkspacePage";
import { loginAs, renderApp } from "@/test/utils";
import { server } from "@/test/setup";

/** The workspace reads the task id from the route. */
const ROUTE = "/annotate/tasks/1";

describe("Annotation workspace shortcuts", () => {
  it("shows the item, the progress and the label options", async () => {
    loginAs("annotator");
    renderApp(<WorkspacePage />, { route: ROUTE, routePath: "/annotate/tasks/:taskId" });

    expect(await screen.findByText("Your label")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Valid false premise/ })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Premise is true/ })).toBeInTheDocument();
    expect(screen.getByText(/Item 1/)).toBeInTheDocument();
  });

  it("picks a label with its number key", async () => {
    loginAs("annotator");
    const user = userEvent.setup();
    renderApp(<WorkspacePage />, { route: ROUTE, routePath: "/annotate/tasks/:taskId" });

    const second = await screen.findByRole("radio", { name: /Premise is true/ });
    expect(second).toHaveAttribute("aria-checked", "false");

    await user.keyboard("2");

    await waitFor(() =>
      expect(screen.getByRole("radio", { name: /Premise is true/ })).toHaveAttribute("aria-checked", "true"),
    );
  });

  it("saves the item with Enter", async () => {
    loginAs("annotator");
    const user = userEvent.setup();
    let saved: Record<string, unknown> | null = null;
    server.use(
      http.post("*/api/v1/annotation-items/:id/annotations/", async ({ request }) => {
        saved = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          item: null,
          done: 1,
          total: 300,
        });
      }),
    );

    renderApp(<WorkspacePage />, { route: ROUTE, routePath: "/annotate/tasks/:taskId" });

    // The shortcuts only work once the item is on screen.
    await screen.findByText("Your label");
    await user.keyboard("1");
    await user.keyboard("{Enter}");

    await waitFor(() => expect(saved).not.toBeNull());
    expect(saved).toMatchObject({ labels: { label: "valid" } });
  });

  it("skips the item with S", async () => {
    loginAs("annotator");
    const user = userEvent.setup();
    let saved: Record<string, unknown> | null = null;
    server.use(
      http.post("*/api/v1/annotation-items/:id/annotations/", async ({ request }) => {
        saved = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ item: null, done: 1, total: 300 });
      }),
    );

    renderApp(<WorkspacePage />, { route: ROUTE, routePath: "/annotate/tasks/:taskId" });

    await screen.findByText("Your label");
    await user.keyboard("s");

    await waitFor(() => expect(saved).not.toBeNull());
    expect(saved).toMatchObject({ skipped: true });
  });

  it("opens the guidelines with G", async () => {
    loginAs("annotator");
    const user = userEvent.setup();
    renderApp(<WorkspacePage />, { route: ROUTE, routePath: "/annotate/tasks/:taskId" });

    await screen.findByText("Your label");
    await user.keyboard("g");

    const sheet = await screen.findByRole("dialog");
    expect(sheet).toHaveTextContent("Guidelines");
  });

  it("ignores the shortcuts while the annotator is typing", async () => {
    loginAs("annotator");
    const user = userEvent.setup();
    renderApp(<WorkspacePage />, { route: ROUTE, routePath: "/annotate/tasks/:taskId" });

    await screen.findByText("Your label");
    const comment = screen.getByLabelText("Comment");
    await user.click(comment);
    await user.keyboard("2");

    expect(screen.getByRole("radio", { name: /Premise is true/ })).toHaveAttribute("aria-checked", "false");
  });
});
