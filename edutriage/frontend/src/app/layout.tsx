import * as React from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  ChevronRight,
  ChevronsUpDown,
  FlaskRound,
  LogOut,
  Menu,
  Monitor,
  Moon,
  RotateCcw,
  Sun,
} from "lucide-react";
import { api } from "@/api/client";
import { useHealth } from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/dialog";
import { Segmented } from "@/components/ui/form-controls";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Tooltip,
} from "@/components/ui/menu";
import { Avatar, StatusDot } from "@/components/ui/misc";
import { Logo } from "@/components/logo";
import { ThemeToggle } from "@/components/theme-toggle";
import { cn, isMockMode } from "@/lib/utils";
import { hasRole, ROLE_LABEL, useAuth, useUser } from "./auth";
import { navFor } from "./navigation";
import { CrumbProvider, useCrumbState } from "./page-meta";
import { useTheme, type ThemePreference } from "./theme";

function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  const user = useUser();
  const groups = navFor(user.role);
  return (
    <nav className="flex flex-col gap-7 px-4" aria-label="Main">
      {groups.map((g) => (
        <div key={g.label}>
          <p className="mb-2 px-3 font-mono text-[10px] font-medium uppercase tracking-[0.16em] text-faint">{g.label}</p>
          <ul className="flex flex-col gap-1">
            {g.items.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "group flex min-h-10 items-center gap-3 rounded-lg px-3 py-2 text-[13px] font-medium text-muted-foreground transition-colors hover:bg-hover hover:text-foreground",
                      isActive && "bg-primary/12 text-primary ring-1 ring-inset ring-primary/15",
                    )
                  }
                >
                  <item.icon className="size-4 shrink-0" />
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function ThemeSwitch() {
  const { preference, setPreference } = useTheme();
  return (
    <Segmented<ThemePreference>
      size="sm"
      value={preference}
      onChange={setPreference}
      options={[
        { value: "light", label: <Sun aria-label="Light" /> },
        { value: "dark", label: <Moon aria-label="Dark" /> },
        { value: "system", label: <Monitor aria-label="System" /> },
      ]}
    />
  );
}

function UserMenu() {
  const user = useUser();
  const { logout } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();

  async function resetDemo() {
    await api.post("mock/reset/");
    qc.clear();
    toast.success("Demo data reset");
    navigate(0);
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className="flex w-full items-center gap-3 rounded-lg p-2.5 text-left transition-colors hover:bg-hover">
          <Avatar name={user.display_name} />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-medium">{user.display_name}</span>
            <span className="block truncate text-xs text-muted-foreground">{ROLE_LABEL[user.role]}</span>
          </span>
          <ChevronsUpDown className="size-4 text-muted-foreground" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="start" className="w-60">
        <DropdownMenuLabel>
          <span className="block truncate font-medium text-foreground">{user.display_name}</span>
          <span className="block truncate">{user.email}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <div className="flex items-center justify-between px-2 py-1.5 text-[13px]">
          <span>Theme</span>
          <ThemeSwitch />
        </div>
        <DropdownMenuSeparator />
        {isMockMode && (
          <DropdownMenuItem onSelect={resetDemo}>
            <RotateCcw />
            Reset demo data
          </DropdownMenuItem>
        )}
        <DropdownMenuItem
          onSelect={() => {
            logout();
            navigate("/login");
          }}
        >
          <LogOut />
          Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function SidebarInner({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <div className="flex h-full flex-col">
      <div className="flex min-h-24 shrink-0 flex-col justify-center gap-2 px-7">
        <Link to="/" onClick={onNavigate} className="w-fit rounded-md">
          <Logo />
        </Link>
        <p className="pl-[43px] font-mono text-[10px] uppercase tracking-[0.18em] text-faint">AutomaTex</p>
      </div>
      <div className="scrollbar-thin flex-1 overflow-y-auto pb-6 pt-3">
        <SidebarNav onNavigate={onNavigate} />
      </div>
      <div className="border-t border-border p-3">
        <UserMenu />
      </div>
    </div>
  );
}

function HealthIndicator() {
  const user = useUser();
  const allowed = hasRole(user, ["researcher"]);
  const { data, isError } = useHealth(allowed);
  if (!allowed) return null;
  const tone = isError ? "red" : !data ? "gray" : data.worker.status === "online" ? "green" : "amber";
  const label = isError ? "API unreachable" : !data ? "Checking…" : data.worker.status === "online" ? "All systems normal" : "Worker offline";
  return (
    <Tooltip content={label}>
      <Link
        to="/admin/system"
        className="hidden h-8 items-center gap-2 rounded-md border border-border px-2.5 text-xs text-muted-foreground transition-colors hover:bg-hover hover:text-foreground sm:inline-flex"
      >
        <StatusDot tone={tone} />
        Status
      </Link>
    </Tooltip>
  );
}

function Topbar({ onMenu }: { onMenu: () => void }) {
  const crumbs = useCrumbState();
  return (
    <header className="automatex-topbar sticky top-0 z-30 flex h-16 shrink-0 items-center gap-3 border-b border-border bg-background/90 px-4 backdrop-blur-md sm:px-6 lg:px-8">
      <Button variant="ghost" size="icon-sm" className="lg:hidden" onClick={onMenu} aria-label="Open navigation">
        <Menu />
      </Button>
      <nav aria-label="Breadcrumb" className="min-w-0 flex-1">
        <ol className="flex min-w-0 items-center gap-1.5 text-[13px]">
          {crumbs.map((c, i) => {
            const last = i === crumbs.length - 1;
            return (
              <li key={`${c.label}-${i}`} className={cn("flex min-w-0 items-center gap-1.5", !last && "hidden sm:flex")}>
                {i > 0 && <ChevronRight className="size-3.5 shrink-0 text-faint" />}
                {c.to && !last ? (
                  <Link to={c.to} className="truncate text-muted-foreground transition-colors hover:text-foreground">
                    {c.label}
                  </Link>
                ) : (
                  <span className={cn("truncate", last ? "font-medium text-foreground" : "text-muted-foreground")}>{c.label}</span>
                )}
              </li>
            );
          })}
        </ol>
      </nav>
      <div className="flex items-center gap-2">
        <span className="automatex-theme-label mr-3 hidden items-center gap-2 font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground xl:inline-flex">
          <span className="size-1.5 rounded-full bg-primary" aria-hidden />
          AutomaTex
        </span>
        {isMockMode && (
          <Tooltip content="The app is using the in-browser mock API. Data and metrics are synthetic samples.">
            <span>
              <Badge tone="amber" size="md" className="cursor-default">
                <FlaskRound />
                <span className="hidden sm:inline">Mock API</span>
              </Badge>
            </span>
          </Tooltip>
        )}
        <HealthIndicator />
        <ThemeToggle />
      </div>
    </header>
  );
}

export function AppShell() {
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const location = useLocation();
  React.useEffect(() => setMobileOpen(false), [location.pathname]);

  return (
    <CrumbProvider>
      <div className="flex min-h-dvh bg-background">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:shadow-md"
        >
          Skip to content
        </a>
        <aside className="automatex-sidebar fixed inset-y-0 left-0 z-40 hidden w-64 border-r border-border bg-surface lg:block">
          <SidebarInner />
        </aside>
        <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
          <SheetContent side="left" className="automatex-sidebar w-72 bg-surface p-0" aria-describedby={undefined}>
            <SheetTitle className="sr-only">Navigation</SheetTitle>
            <SidebarInner onNavigate={() => setMobileOpen(false)} />
          </SheetContent>
        </Sheet>
        <div className="flex min-w-0 flex-1 flex-col lg:pl-64">
          <Topbar onMenu={() => setMobileOpen(true)} />
          <main id="main" className="flex-1">
            <Outlet />
          </main>
        </div>
      </div>
    </CrumbProvider>
  );
}

export function PageContainer({ className, children, wide }: { className?: string; children: React.ReactNode; wide?: boolean }) {
  return (
    <div className={cn("mx-auto w-full px-4 py-8 sm:px-6 lg:px-8", wide ? "max-w-[1400px]" : "max-w-6xl", className)}>
      {children}
    </div>
  );
}
