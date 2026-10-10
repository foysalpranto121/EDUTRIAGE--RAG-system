import { Link, useRouteError } from "react-router";
import { ArrowLeft, Lock, SearchX, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth, ROLE_HOME } from "@/app/auth";

function Shell({ icon: Icon, code, title, body, action }: { icon: typeof Lock; code: string; title: string; body: string; action?: React.ReactNode }) {
  return (
    <div className="flex min-h-[70dvh] items-center justify-center px-4">
      <div className="flex max-w-md flex-col items-center text-center">
        <div className="mb-5 flex size-11 items-center justify-center rounded-xl border border-border bg-surface shadow-sm">
          <Icon className="size-5 text-muted-foreground" />
        </div>
        <p className="font-mono text-xs text-faint">{code}</p>
        <h1 className="mt-1 text-xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-2 text-sm text-muted-foreground">{body}</p>
        <div className="mt-6">{action}</div>
      </div>
    </div>
  );
}

function HomeButton() {
  const { user } = useAuth();
  return (
    <Button variant="secondary" asChild>
      <Link to={user ? ROLE_HOME[user.role] : "/login"}>
        <ArrowLeft />
        Go to your home page
      </Link>
    </Button>
  );
}

export function ForbiddenPage() {
  return <Shell icon={Lock} code="403" title="You don't have access to this page" body="This page is for a different role. Ask an admin if you need access." action={<HomeButton />} />;
}

export default function NotFoundPage() {
  return <Shell icon={SearchX} code="404" title="Page not found" body="The page you're looking for doesn't exist or was moved." action={<HomeButton />} />;
}

export function RouteErrorPage() {
  const error = useRouteError() as Error | undefined;
  return (
    <Shell
      icon={TriangleAlert}
      code="Error"
      title="Something went wrong"
      body={error?.message ?? "An unexpected error occurred while loading this page."}
      action={
        <Button variant="secondary" onClick={() => window.location.reload()}>
          Reload the page
        </Button>
      }
    />
  );
}
