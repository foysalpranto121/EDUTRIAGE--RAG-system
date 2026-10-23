import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { AnnotationTask, ReviewImportSummary } from "@/api/types";
import { ImportReviewsDialog } from "./ReviewFiles";
import { loginAs, renderApp } from "@/test/utils";
import { server } from "@/test/setup";

const task: AnnotationTask = {
  id: 91, type: "dataset_review", title: "Public science review", description: "", guidelines: "",
  label_schema: { kind: "dataset_review", allow_comment: true }, blind: false, status: "active", item_count: 120,
  my_done: 0, my_target: 0, created_at: "2026-10-22T00:00:00Z", created_by: "Researcher", annotators: [],
};

const summary = (dryRun: boolean): ReviewImportSummary => ({
  task_id: 91, annotator: "reviewer.one@example.org", annotator_name: "Reviewer One", exported_at: "2026-10-23T08:00:00Z",
  in_file: 120, added: 118, already_present: 2, dry_run: dryRun, file_sha256: dryRun ? null : "a".repeat(64),
});

function open() {
  loginAs("researcher");
  renderApp(<ImportReviewsDialog task={task} />);
}

const workbook = () => new File(["xlsx"], "reviews.xlsx", { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });

describe("Importing a reviewer's file", () => {
  it("checks the file first and imports only when the researcher confirms", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(http.post("*/api/v1/annotation-tasks/91/import-reviews/", () => HttpResponse.json(summary(++calls === 1))));
    open();
    await user.click(screen.getByRole("button", { name: /Import reviewer file/ }));
    await user.upload(screen.getByLabelText("Reviewer file"), workbook());
    expect(await screen.findByText("Ready to import 118 reviews by Reviewer One")).toBeInTheDocument();
    expect(screen.getByText(/120 reviews in the file: 118 new, 2 already/)).toBeInTheDocument();
    expect(calls).toBe(1);

    await user.click(screen.getByRole("button", { name: "Import 118 reviews" }));
    expect(await screen.findByText("Reviewer One: 118 reviews added")).toBeInTheDocument();
    expect(calls).toBe(2);
  });

  it("lists every reason a file is refused and offers no import", async () => {
    const user = userEvent.setup();
    server.use(http.post("*/api/v1/annotation-tasks/91/import-reviews/", () => HttpResponse.json(
      { code: "validation_error", message: "Invalid input.", field_errors: { file: ["line 4 (item 77): the question differs from the main database's copy", "line 9 (item 81): already reviewed by reviewer.one@example.org with different labels"] } },
      { status: 400 },
    )));
    open();
    await user.click(screen.getByRole("button", { name: /Import reviewer file/ }));
    await user.upload(screen.getByLabelText("Reviewer file"), workbook());
    expect(await screen.findByText("This file cannot be imported. Nothing was added.")).toBeInTheDocument();
    expect(screen.getByText(/item 77/)).toBeInTheDocument();
    expect(screen.getByText(/item 81/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import reviews" })).toBeDisabled();
  });
});
