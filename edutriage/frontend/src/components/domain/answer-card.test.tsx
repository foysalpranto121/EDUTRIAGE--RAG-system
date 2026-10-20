import { describe, expect, it } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AnswerCard } from "@/components/domain/answer-card";
import { CHUNK_ID, CITATION, makeResponse, makeRun } from "@/test/fixtures";
import { loginAs, renderApp } from "@/test/utils";
import { server } from "@/test/setup";

describe("AnswerCard", () => {
  it("shows the answer, its explanation and the sources of an answered run", () => {
    renderApp(<AnswerCard run={makeRun()} />);

    expect(screen.getByText("The Moon does not make its own light.")).toBeInTheDocument();
    expect(screen.getByText("It reflects light from the Sun.")).toBeInTheDocument();
    expect(screen.getByText("Sources")).toBeInTheDocument();
    expect(screen.getByText(CITATION.label)).toBeInTheDocument();
  });

  it("numbers the citations in the order the answer uses them", () => {
    renderApp(<AnswerCard run={makeRun()} />);

    const chip = screen.getByRole("button", { name: `Open source 1: ${CITATION.label}` });
    expect(chip).toHaveTextContent("1");
  });

  it("opens the passage of a citation in the evidence drawer", async () => {
    const user = userEvent.setup();
    renderApp(<AnswerCard run={makeRun()} />);

    await user.click(screen.getByRole("button", { name: `Open source 1: ${CITATION.label}` }));

    expect(await screen.findByText(/Source 1/)).toBeInTheDocument();
  });

  it("shows the correction and the assumption of a premise-corrected run", () => {
    const response = makeResponse({
      outcome: "premise_corrected",
      premise: {
        statement: "The Moon makes its own light.",
        correction: "The Moon reflects light from the Sun.",
        citation: CITATION,
      },
    });

    renderApp(<AnswerCard run={makeRun({ response })} />);

    expect(screen.getByText("Your question assumes")).toBeInTheDocument();
    expect(screen.getByText(/The Moon makes its own light/)).toBeInTheDocument();
    expect(screen.getByText(/Your textbook says/)).toBeInTheDocument();
    expect(screen.getByText(/The Moon reflects light from the Sun\./)).toBeInTheDocument();
  });

  it("offers the teacher instead of an answer for a deferred run", () => {
    const response = makeResponse({
      outcome: "deferred",
      short_answer: "",
      explanation: [],
      deferral: {
        reason: "out_of_syllabus",
        message: "This topic isn't in the part of the textbook you've studied.",
        nearest_lesson: {
          id: 7,
          title: "Gravity and Orbits",
          chapter_number: 3,
          chapter_title: "Forces",
        },
      },
    });

    renderApp(<AnswerCard run={makeRun({ response })} />);

    expect(screen.getByText(/isn't in the part of the textbook/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Send to my teacher/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Open “Gravity and Orbits”/ })).toBeInTheDocument();
    expect(screen.queryByText("Sources")).not.toBeInTheDocument();
  });

  it("hides the sources of a compact card", () => {
    renderApp(<AnswerCard run={makeRun()} compact />);

    expect(screen.queryByText("Sources")).not.toBeInTheDocument();
    expect(screen.getByText("The Moon does not make its own light.")).toBeInTheDocument();
  });

  it("sends the thumbs-up as feedback", async () => {
    loginAs("student");
    const user = userEvent.setup();
    const sent: { body?: Record<string, unknown> } = {};
    server.use(
      http.post("*/api/v1/responses/:id/feedback/", async ({ request }) => {
        sent.body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ status: "ok" });
      }),
    );

    renderApp(<AnswerCard run={makeRun()} />);

    await user.click(screen.getByRole("button", { name: "Mark as helpful" }));

    await waitFor(() => expect(sent.body).toBeDefined());
    expect(sent.body).toMatchObject({ helpful: true });
  });

  it("sends the flag with the reason and the flagged flag", async () => {
    loginAs("student");
    const user = userEvent.setup();
    const sent: { body?: Record<string, unknown> } = {};
    server.use(
      http.post("*/api/v1/responses/:id/feedback/", async ({ request }) => {
        sent.body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ status: "ok" });
      }),
    );

    renderApp(<AnswerCard run={makeRun()} />);

    await user.click(screen.getByRole("button", { name: "Report a problem" }));
    await user.click(await screen.findByRole("radio", { name: /The answer is wrong/ }));
    await user.click(screen.getByRole("button", { name: "Send report" }));

    await waitFor(() => expect(sent.body).toBeDefined());
    // The contract requires the flag itself, not only the reason.
    expect(sent.body).toMatchObject({ flagged: true });
    expect(String(sent.body?.flag_reason)).toContain("The answer is wrong");
  });

  it("shows why a run failed", () => {
    const run = makeRun({
      status: "failed",
      response: null,
      error: { code: "pipeline_error", message: "The model server did not answer." },
    });

    renderApp(<AnswerCard run={run} />);

    expect(screen.getByText("The tutor couldn't answer this question")).toBeInTheDocument();
    expect(screen.getByText("The model server did not answer.")).toBeInTheDocument();
  });

  it("cites the same chunk once, even when two sentences use it", () => {
    const response = makeResponse({
      explanation: [
        { text: "It reflects light from the Sun.", citations: [CITATION] },
        { text: "That is why the Moon looks bright.", citations: [CITATION] },
      ],
    });

    renderApp(<AnswerCard run={makeRun({ response })} />);

    expect(screen.getAllByRole("button", { name: `Open source 1: ${CITATION.label}` })).toHaveLength(2);
    expect(screen.getByText(CITATION.label)).toBeInTheDocument();
    expect(CHUNK_ID).toBe(CITATION.chunk_id);
  });
});
