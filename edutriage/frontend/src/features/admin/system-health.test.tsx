import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { SystemHealth } from "@/api/types";
import SystemHealthPage from "./SystemHealthPage";
import { loginAs, renderApp } from "@/test/utils";
import { server } from "@/test/setup";

const health: SystemHealth = {
  mock: false,
  database: { status: "ok", engine: "PostgreSQL 18.1", latency_ms: 1.2, size_mb: 512 },
  worker: { status: "online", last_heartbeat: "2026-10-22T10:00:00Z", concurrency: 1 },
  llm_server: { status: "online", model: "qwen2.5-3b-instruct", base_url: "http://127.0.0.1:8080", tokens_per_second: 18.5 },
  gpu: { name: "NVIDIA GeForce RTX 3050 Ti Laptop GPU", vram_total_mb: 4096, vram_used_mb: 2500 },
  queue: { running: null, waiting: [] },
  performance: {
    pilot: {
      file: "pilot-generator-20261022.json",
      date: "2026-10-22",
      model: "qwen2.5-3b-instruct",
      build: "b11493-847f447c3",
      attested: true,
      calls: 18,
      errors: 0,
      json_valid_rate: 1,
      generated_tokens_per_second: 53.59,
      draft_latency_p50_ms: 1829.8,
      draft_latency_p95_ms: 2446.32,
      peak_vram_mb: 2468,
      estimate_tokens_per_second: [35, 55],
      estimate_vram_gb: [2.6, 2.8],
    },
    recent_runs: { n: 20, latency_p50_ms: 9200, latency_p95_ms: 28500, tokens_per_second: 18.5, peak_vram_mb: 3650 },
  },
};

function show(body: SystemHealth) {
  loginAs("researcher");
  server.use(http.get("*/api/v1/system/health/", () => HttpResponse.json(body)));
  renderApp(<SystemHealthPage />, { route: "/admin/system", routePath: "/admin/system" });
}

describe("System health · measured performance", () => {
  it("shows the pilot next to the proposal estimates and the recent real runs", async () => {
    show(health);
    expect(await screen.findByRole("heading", { name: "Measured performance" })).toBeInTheDocument();
    expect(screen.getByText("53.6")).toBeInTheDocument();
    expect(screen.getByText("proposal 35–55 tokens/s")).toBeInTheDocument();
    expect(screen.getByText("1.8 s · 2.4 s")).toBeInTheDocument();
    expect(screen.getByText("2.41 GB")).toBeInTheDocument();
    expect(screen.getByText("proposal 2.6–2.8 GB")).toBeInTheDocument();
    expect(screen.getByText("Weights attested")).toBeInTheDocument();
    expect(screen.getByText("9.2 s · 29 s")).toBeInTheDocument();
    expect(screen.getByText("3,650 MB")).toBeInTheDocument();
  });

  it("says how to measure when nothing has been measured", async () => {
    show({ ...health, performance: { pilot: null, recent_runs: null } });
    expect(await screen.findByText(/No pilot yet/)).toBeInTheDocument();
    expect(screen.getByText("No real-pipeline runs yet. Mock runs are not counted.")).toBeInTheDocument();
  });
});
