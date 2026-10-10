import * as React from "react";
import { Link } from "react-router";
import { Logo } from "@/components/logo";
import { ThemeToggle } from "@/components/theme-toggle";

export function AuthLayout({ title, subtitle, children, footer }: { title: string; subtitle?: React.ReactNode; children: React.ReactNode; footer?: React.ReactNode }) {
  React.useEffect(() => {
    document.title = `${title} · EduTriage`;
  }, [title]);
  return (
    <div className="relative flex min-h-dvh flex-col bg-background">
      <div className="bg-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse_at_top,black_20%,transparent_70%)] opacity-60" aria-hidden />
      <header className="relative flex h-16 items-center justify-between px-6">
        <Link to="/login" className="rounded-md">
          <Logo />
        </Link>
        <ThemeToggle />
      </header>
      <main className="relative flex flex-1 items-start justify-center px-4 pb-16 pt-8 sm:pt-16">
        <div className="w-full max-w-[400px]">
          <div className="mb-8 text-center">
            <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
            {subtitle && <p className="mt-2 text-sm text-muted-foreground">{subtitle}</p>}
          </div>
          {children}
          {footer && <div className="mt-8 text-center text-[13px] text-muted-foreground">{footer}</div>}
        </div>
      </main>
      <footer className="relative px-6 py-5 text-center text-xs text-faint">
        Answers grounded in your course textbook · Runs locally, student questions stay on this device
      </footer>
    </div>
  );
}
