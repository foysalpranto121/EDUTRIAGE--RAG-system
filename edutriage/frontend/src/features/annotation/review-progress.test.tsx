import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { CampaignProgress } from "@/api/types";
import ReviewProgressPage from "./ReviewProgressPage";
import { loginAs, renderApp } from "@/test/utils";
import { server } from "@/test/setup";

const progress: CampaignProgress = {
  task: { id: 6, title: "EduRel v1 review", type: "dataset_review", status: "active" },
  generated_at: "2026-10-22T10:00:00Z",
  required_reviewers: 2,
  totals: { items: 200, reviews_done: 180, reviews_needed: 400, items_with_reviews: 120 },
  stages: { not_started: 80, partly_reviewed: 60, awaiting_adjudication: 20, approved: 35, rejected: 5 },
  throughput: { last_hour: 12, last_24h: 48, per_hour_24h: 2, remaining_reviews: 220, eta_hours: 110 },
  reviewers: [
    { id: 1, name: "Reviewer One", done: 100, target: 200, last_active: "2026-10-22T09:59:00Z", last_hour: 7 },
    { id: 2, name: "Reviewer Two", done: 80, target: 200, last_active: null, last_hour: 5 },
  ],
  strata: [
    { stratum: "S3:test", items: 120, reviewed: 50, approved: 30, rejected: 4 },
    { stratum: "S1:train", items: 80, reviewed: 10, approved: 5, rejected: 1 },
  ],
  audit: [
    { slice: "S1", sample: 100, adjudicated: 40, rejected: 1, corrected: 1, error_rate: 0.05, error_rate_upper_95: 0.17, threshold: 0.1, state: "on_track" },
    { slice: "S2", sample: 100, adjudicated: 20, rejected: 2, corrected: 1, error_rate: 0.15, error_rate_upper_95: 0.36, threshold: 0.1, state: "at_risk" },
  ],
  labels: null,
  export_ready: false,
  blockers: ["160 questions are not adjudicated yet"],
};

function show(body: CampaignProgress = progress) {
  loginAs("researcher");
  server.use(http.get("*/api/v1/annotation-tasks/6/live-progress/", () => HttpResponse.json(body)));
  renderApp(<ReviewProgressPage />, { route: "/research/annotation/6/progress", routePath: "/research/annotation/:taskId/progress" });
}

describe("Live review progress", () => {
  it("shows adjudication, reviews, backlog and the finish estimate", async () => {
    show();
    expect(await screen.findByRole("heading", { name: "Review progress" })).toBeInTheDocument();
    expect(screen.getByText("20%")).toBeInTheDocument();
    expect(screen.getByText("40 of 200 questions")).toBeInTheDocument();
    expect(screen.getByText("of 400 needed (2 per question)")).toBeInTheDocument();
    expect(screen.getByText("~110 h")).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();
  });

  it("judges each audit slice against the 10% limit with a label, not color alone", async () => {
    show();
    expect(await screen.findByText("On track")).toBeInTheDocument();
    expect(screen.getByText("Above the limit so far")).toBeInTheDocument();
  });

  it("lists strata, reviewers and the blockers before export", async () => {
    show();
    expect(await screen.findByText("Reviewer One")).toBeInTheDocument();
    expect(screen.getByText("S3")).toBeInTheDocument();
    expect(screen.getByText(/160 questions are not adjudicated yet/)).toBeInTheDocument();
    expect(screen.getByText("Rejected (excluded)")).toBeInTheDocument();
  });

  it("can pause the live updates", async () => {
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByRole("button", { name: /Pause updates/ }));
    expect(screen.getByText("Paused")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Resume updates/ })).toBeInTheDocument();
  });

  it("says when the campaign is ready for the release build", async () => {
    show({ ...progress, export_ready: true, blockers: [] });
    expect(await screen.findByText("Ready for the next step")).toBeInTheDocument();
  });
});
