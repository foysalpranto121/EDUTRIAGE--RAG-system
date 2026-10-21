import * as React from "react";
import { Link } from "react-router";
import { ArrowRight, BookOpen, CornerDownRight, Quote } from "lucide-react";
import { Logo } from "@/components/logo";
import { ThemeToggle } from "@/components/theme-toggle";

export function AuthLayout({ title, subtitle, children, footer }: { title: string; subtitle?: React.ReactNode; children: React.ReactNode; footer?: React.ReactNode }) {
  React.useEffect(() => {
    document.title = `${title} · EduTriage`;
  }, [title]);
  return (
    <div className="flex min-h-dvh flex-col bg-background">
      <header className="mx-auto flex h-20 w-full max-w-[1440px] shrink-0 items-center justify-between gap-4 px-5 sm:px-10 lg:px-14">
        <Link to="/login" className="rounded-md">
          <Logo />
        </Link>
        <div className="flex items-center gap-4">
          <span className="hidden font-mono text-[10px] uppercase tracking-[0.2em] text-muted-foreground sm:block">AutomaTex</span>
          <ThemeToggle />
        </div>
      </header>
      <main className="mx-auto grid w-full max-w-[1240px] flex-1 items-center gap-12 px-5 pb-10 pt-6 sm:px-10 sm:py-12 lg:grid-cols-[1.1fr_1fr] lg:gap-20 lg:px-14">
        <section className="hidden min-w-0 pb-6 lg:block" aria-labelledby="auth-intro-heading">
          <div className="automatex-eyebrow mb-7 flex items-center gap-3 text-primary">
            <span className="h-px w-8 bg-primary" aria-hidden />
            A clearer way to learn
          </div>
          <h2 id="auth-intro-heading" className="font-[family-name:var(--font-display)] text-[54px] font-normal leading-[1.12] tracking-[-0.045em] xl:text-[62px]">
            From a question<br />
            to <span className="italic text-primary">understanding.</span>
          </h2>
          <p className="mt-6 max-w-[390px] text-[15px] leading-7 text-muted-foreground">
            A thoughtful space to explore your course, follow the evidence, and build on what you know.
          </p>

          <div className="mt-10 max-w-[400px] rounded-2xl border border-border bg-[var(--card)] p-6 shadow-sm">
            <div className="mb-6 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs font-medium text-primary">
                <BookOpen className="size-4" aria-hidden />
                Your textbook, connected
              </div>
              <Quote className="size-5 text-primary/40" aria-hidden />
            </div>
            <div className="space-y-2.5" aria-hidden>
              <div className="h-2 w-4/5 rounded-full bg-border" />
              <div className="h-2 w-full rounded-full bg-primary/20" />
              <div className="h-2 w-3/4 rounded-full bg-primary/20" />
              <div className="h-2 w-11/12 rounded-full bg-border" />
            </div>
            <div className="mt-6 flex items-start gap-3 border-t border-border pt-4 text-xs leading-5 text-muted-foreground">
              <CornerDownRight className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
              Follow each citation back to the passage behind the answer.
            </div>
          </div>
          <div className="mt-8 flex flex-wrap items-center gap-x-3 gap-y-2 text-[11px] font-medium text-muted-foreground">
            <span>Ask a question</span>
            <ArrowRight className="size-3 text-primary" aria-hidden />
            <span>Explore the evidence</span>
            <ArrowRight className="size-3 text-primary" aria-hidden />
            <span>Learn with context</span>
          </div>
        </section>

        <div className="mx-auto w-full min-w-0 max-w-[440px] rounded-2xl border border-border bg-[var(--card)] px-6 py-8 shadow-md sm:px-9 sm:py-10">
          <div className="mb-8">
            <p className="automatex-eyebrow mb-3 text-primary">Your learning workspace</p>
            <h1 className="font-[family-name:var(--font-display)] text-[30px] font-normal leading-tight tracking-tight">{title}</h1>
            {subtitle && <p className="mt-3 text-[13px] leading-6 text-muted-foreground">{subtitle}</p>}
          </div>
          {children}
          {footer && <div className="mt-7 border-t border-border pt-6 text-center text-[13px] text-muted-foreground">{footer}</div>}
        </div>
      </main>
      <footer className="mx-auto flex w-full max-w-[1440px] flex-wrap items-center justify-between gap-2 px-5 py-5 text-[11px] text-muted-foreground sm:px-10 lg:px-14">
        <span>Grounded in your textbook. Designed for thoughtful learning.</span>
        <span className="font-mono tracking-wide">AutomaTex / EduTriage</span>
      </footer>
    </div>
  );
}
