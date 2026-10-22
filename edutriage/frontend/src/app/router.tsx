import * as React from "react";
import { createBrowserRouter } from "react-router";
import { Skeleton } from "@/components/ui/misc";
import { RouteErrorPage } from "@/features/misc/ErrorPages";
import { AppShell, PageContainer } from "./layout";
import { HomeRedirect, PublicOnly, RequireAuth, RoleGate } from "./guards";

const page = (loader: () => Promise<{ default: React.ComponentType }>) => {
  const C = React.lazy(loader);
  return (
    <React.Suspense fallback={<PageFallback />}>
      <C />
    </React.Suspense>
  );
};

function PageFallback() {
  return (
    <PageContainer>
      <Skeleton className="h-7 w-56" />
      <Skeleton className="mt-3 h-4 w-96 max-w-full" />
      <div className="mt-8 grid gap-3">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    </PageContainer>
  );
}

export const router = createBrowserRouter([
  {
    errorElement: <RouteErrorPage />,
    children: [
      {
        element: <PublicOnly />,
        children: [
          { path: "/login", element: page(() => import("@/features/auth/LoginPage")) },
          { path: "/register", element: page(() => import("@/features/auth/RegisterPage")) },
        ],
      },
      {
        element: <RequireAuth />,
        children: [
          {
            element: <AppShell />,
            errorElement: <RouteErrorPage />,
            children: [
              { path: "/", element: <HomeRedirect /> },
              {
                element: <RoleGate roles={["student", "teacher", "researcher"]} />,
                children: [
                  { path: "/ask", element: page(() => import("@/features/tutor/AskPage")) },
                  { path: "/ask/:conversationId", element: page(() => import("@/features/tutor/ConversationPage")) },
                  { path: "/history", element: page(() => import("@/features/tutor/HistoryPage")) },
                ],
              },
              {
                element: <RoleGate roles={["teacher"]} />,
                children: [
                  { path: "/reviews", element: page(() => import("@/features/teacher/ReviewsPage")) },
                  { path: "/insights", element: page(() => import("@/features/teacher/InsightsPage")) },
                ],
              },
              {
                element: <RoleGate roles={["teacher", "researcher"]} />,
                children: [
                  { path: "/textbooks", element: page(() => import("@/features/curriculum/TextbooksPage")) },
                  { path: "/textbooks/:id", element: page(() => import("@/features/curriculum/TextbookDetailPage")) },
                ],
              },
              {
                element: <RoleGate roles={["researcher"]} />,
                children: [
                  { path: "/corpus-versions", element: page(() => import("@/features/curriculum/CorpusVersionsPage")) },
                  { path: "/research/experiments", element: page(() => import("@/features/research/ExperimentsPage")) },
                  { path: "/research/experiments/new", element: page(() => import("@/features/research/NewExperimentPage")) },
                  { path: "/research/experiments/:id", element: page(() => import("@/features/research/ExperimentDetailPage")) },
                  { path: "/research/inspector/:runId", element: page(() => import("@/features/research/InspectorPage")) },
                  { path: "/research/compare", element: page(() => import("@/features/research/ComparePage")) },
                  { path: "/research/playground", element: page(() => import("@/features/research/PlaygroundPage")) },
                  { path: "/research/datasets", element: page(() => import("@/features/research/DatasetsPage")) },
                  { path: "/research/datasets/:id", element: page(() => import("@/features/research/DatasetDetailPage")) },
                  { path: "/research/systems", element: page(() => import("@/features/research/SystemsPage")) },
                  { path: "/research/annotation", element: page(() => import("@/features/annotation/TasksAdminPage")) },
                  { path: "/research/annotation/:taskId", element: page(() => import("@/features/annotation/TaskDetailPage")) },
                  {
                    path: "/research/annotation/:taskId/progress",
                    element: page(() => import("@/features/annotation/ReviewProgressPage")),
                  },
                  { path: "/admin/system", element: page(() => import("@/features/admin/SystemHealthPage")) },
                ],
              },
              {
                element: <RoleGate roles={["annotator", "researcher", "teacher"]} />,
                children: [
                  { path: "/annotate", element: page(() => import("@/features/annotation/MyTasksPage")) },
                  { path: "/annotate/:taskId", element: page(() => import("@/features/annotation/WorkspacePage")) },
                ],
              },
              { path: "*", element: page(() => import("@/features/misc/ErrorPages")) },
            ],
          },
        ],
      },
    ],
  },
]);
