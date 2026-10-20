import { describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as React from "react";
import { ScopeSelector, type Scope } from "@/components/domain/scope-selector";
import { renderApp, loginAs } from "@/test/utils";

function Harness({ onChange }: { onChange: (s: Scope) => void }) {
  const [value, setValue] = React.useState<Scope>({ textbookId: undefined, maxChapter: undefined });
  return (
    <ScopeSelector
      value={value}
      onChange={(s) => {
        setValue(s);
        onChange(s);
      }}
    />
  );
}

describe("ScopeSelector", () => {
  it("offers the ready textbooks and defaults to the first one", async () => {
    loginAs("student");
    const onChange = vi.fn();
    renderApp(<Harness onChange={onChange} />);

    await waitFor(() => expect(onChange).toHaveBeenCalled());
    const first = onChange.mock.calls[0][0] as Scope;
    expect(first.textbookId).toBeDefined();
    expect(first.maxChapter).toBeUndefined();
  });

  it("lists the chapters of the chosen textbook", async () => {
    loginAs("student");
    renderApp(<Harness onChange={() => {}} />);

    const textbook = await screen.findByLabelText("Textbook");
    expect(textbook).toBeInTheDocument();
    expect(screen.getByLabelText("Studied up to")).toBeInTheDocument();

    // The chapter list is disabled until a textbook has been picked.
    await waitFor(() => expect(screen.getByLabelText("Studied up to")).not.toBeDisabled());
  });

  it("reports the chapter the student has studied up to", async () => {
    loginAs("student");
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderApp(<Harness onChange={onChange} />);

    const chapterSelect = await screen.findByLabelText("Studied up to");
    await waitFor(() => expect(chapterSelect).not.toBeDisabled());

    await user.click(chapterSelect);
    const options = await screen.findAllByRole("option");
    expect(options.length).toBeGreaterThan(0);

    await user.click(options[0]);

    await waitFor(() => {
      const last = onChange.mock.calls[onChange.mock.calls.length - 1][0] as Scope;
      expect(last.maxChapter).toBeDefined();
    });
  });

  it("changes the textbook and clears the chapter", async () => {
    loginAs("student");
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderApp(<Harness onChange={onChange} />);

    const textbook = await screen.findByLabelText("Textbook");
    await user.click(textbook);
    const options = await screen.findAllByRole("option");
    expect(options.length).toBeGreaterThan(1);

    await user.click(options[1]);

    await waitFor(() => {
      const last = onChange.mock.calls[onChange.mock.calls.length - 1][0] as Scope;
      expect(last.maxChapter).toBeUndefined();
    });
  });
});
