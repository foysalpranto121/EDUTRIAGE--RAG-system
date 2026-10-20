import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "@/app/auth";
import { PublicOnly, RequireAuth, RoleGate } from "@/app/guards";
import { makeQueryClient } from "@/test/utils";

/** The mock API keys its users by id: student 1, teacher 2, researcher 3, annotator 4, admin 5. */
function signIn(userId: number) {
  localStorage.setItem("edutriage-refresh", `mock-refresh.${userId}`);
}

function renderRoutes(initial: string, roleGate?: string[]) {
  const qc = makeQueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route element={<RequireAuth />}>
              <Route path="/protected" element={<p>Protected page</p>} />
              {roleGate && (
                <Route element={<RoleGate roles={roleGate as never[]} />}>
                  <Route path="/research" element={<p>Research page</p>} />
                </Route>
              )}
              <Route path="*" element={<p>Not found</p>} />
            </Route>
            <Route element={<PublicOnly />}>
              <Route path="/login" element={<p>Login page</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe("Route guards", () => {
  it("shows the loader while the session is checked", () => {
    signIn(1);
    renderRoutes("/protected");

    expect(screen.getByText("Loading EduTriage")).toBeInTheDocument();
  });

  it("sends an anonymous visitor to the login page", async () => {
    renderRoutes("/protected");

    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(screen.queryByText("Protected page")).not.toBeInTheDocument();
  });

  it("lets a signed-in student through", async () => {
    signIn(1);
    renderRoutes("/protected");

    expect(await screen.findByText("Protected page")).toBeInTheDocument();
  });

  it("shows the forbidden page when the role does not match", async () => {
    signIn(1);
    renderRoutes("/research", ["researcher"]);

    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
    expect(screen.queryByText("Research page")).not.toBeInTheDocument();
  });

  it("lets a researcher into the research pages", async () => {
    signIn(3);
    renderRoutes("/research", ["researcher"]);

    expect(await screen.findByText("Research page")).toBeInTheDocument();
  });

  it("lets an admin into every role gate", async () => {
    signIn(5);
    renderRoutes("/research", ["researcher"]);

    expect(await screen.findByText("Research page")).toBeInTheDocument();
  });
});
