import * as React from "react";
import { render, type RenderOptions, type RenderResult } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { tokens } from "@/api/client";
import type { Role } from "@/api/types";
import { EvidenceProvider } from "@/components/domain/evidence";
import { TooltipProvider } from "@/components/ui/menu";

/**
 * The mock API keys its users by id, in the order they are seeded:
 * student, teacher, researcher, annotator, admin.
 */
const ROLE_USER_ID: Record<Role, number> = {
  student: 1,
  teacher: 2,
  researcher: 3,
  annotator: 4,
  admin: 5,
};

/** Signs the test session in as one of the demo users. */
export function loginAs(role: Role = "student") {
  const id = ROLE_USER_ID[role];
  tokens.setPair({
    access: `mock-access.${id}.${Date.now() + 60 * 60_000}`,
    refresh: `mock-refresh.${id}`,
  });
  return id;
}

export function logout() {
  tokens.clear();
}

/**
 * A QueryClient for tests: no retries (a failing request should fail the test,
 * not retry for a minute) and no cache sharing between tests.
 */
export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0, staleTime: 0 },
      mutations: { retry: false },
    },
  });
}

export interface RenderAppOptions extends Omit<RenderOptions, "wrapper"> {
  route?: string;
  /** When set, the component is rendered as the element of this route (so useParams works). */
  routePath?: string;
  queryClient?: QueryClient;
  withEvidence?: boolean;
}

export function renderApp(ui: React.ReactElement, options: RenderAppOptions = {}): RenderResult {
  const {
    route = "/",
    routePath,
    queryClient = makeQueryClient(),
    withEvidence = true,
    ...rest
  } = options;

  function Wrapper({ children }: { children: React.ReactNode }) {
    const content = routePath ? (
      <Routes>
        <Route path={routePath} element={<>{children}</>} />
      </Routes>
    ) : (
      children
    );
    const inner = withEvidence ? <EvidenceProvider>{content}</EvidenceProvider> : content;
    return (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[route]}>
          <TooltipProvider>{inner}</TooltipProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );
  }

  return render(ui, { wrapper: Wrapper, ...rest });
}
