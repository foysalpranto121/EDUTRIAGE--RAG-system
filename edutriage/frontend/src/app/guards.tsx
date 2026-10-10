import { Navigate, Outlet, useLocation } from "react-router";
import type { Role } from "@/api/types";
import { LogoMark } from "@/components/logo";
import { ForbiddenPage } from "@/features/misc/ErrorPages";
import { hasRole, ROLE_HOME, useAuth } from "./auth";

export function FullScreenLoader() {
  return (
    <div className="flex min-h-dvh items-center justify-center bg-background">
      <div className="flex flex-col items-center gap-4">
        <LogoMark className="size-9 animate-pulse" />
        <span className="sr-only">Loading EduTriage</span>
      </div>
    </div>
  );
}

export function RequireAuth() {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "loading") return <FullScreenLoader />;
  if (status === "anonymous") {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  return <Outlet />;
}

export function PublicOnly() {
  const { status, user } = useAuth();
  if (status === "loading") return <FullScreenLoader />;
  if (status === "authenticated" && user) return <Navigate to={ROLE_HOME[user.role]} replace />;
  return <Outlet />;
}

export function RoleGate({ roles }: { roles: Role[] }) {
  const { user } = useAuth();
  if (!hasRole(user, roles)) return <ForbiddenPage />;
  return <Outlet />;
}

export function HomeRedirect() {
  const { user } = useAuth();
  return <Navigate to={user ? ROLE_HOME[user.role] : "/login"} replace />;
}
