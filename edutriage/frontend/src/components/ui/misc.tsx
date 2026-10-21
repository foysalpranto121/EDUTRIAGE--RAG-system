import * as React from "react";
import { Loader2, type LucideIcon } from "lucide-react";
import { cn, initials } from "@/lib/utils";

export function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("animate-pulse rounded-md bg-subtle", className)} {...props} />;
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("size-4 animate-spin text-muted-foreground", className)} aria-label="Loading" />;
}

export function Separator({ className, vertical }: { className?: string; vertical?: boolean }) {
  return (
    <div
      role="separator"
      aria-orientation={vertical ? "vertical" : "horizontal"}
      className={cn(vertical ? "h-full w-px" : "h-px w-full", "shrink-0 bg-border", className)}
    />
  );
}

export function Kbd({ className, ...props }: React.HTMLAttributes<HTMLElement>) {
  return (
    <kbd
      className={cn(
        "inline-flex h-5 min-w-5 items-center justify-center rounded border border-border bg-surface px-1 font-mono text-[11px] font-medium text-muted-foreground shadow-[inset_0_-1px_0_var(--border)]",
        className,
      )}
      {...props}
    />
  );
}

export function Avatar({ name, className }: { name: string; className?: string }) {
  // Deterministic gradient per name, like Vercel's generated avatars.
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  const h1 = hash % 360;
  const h2 = (h1 + 60) % 360;
  return (
    <span
      className={cn(
        "inline-flex size-7 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold text-white",
        className,
      )}
      style={{ background: `linear-gradient(135deg, hsl(${h1} 70% 55%), hsl(${h2} 70% 45%))` }}
      aria-hidden
    >
      {initials(name)}
    </span>
  );
}

export function Progress({
  value,
  className,
  tone = "default",
  label,
}: {
  value: number;
  className?: string;
  tone?: "default" | "blue" | "green" | "amber" | "red";
  label?: string;
}) {
  const pct = Math.max(0, Math.min(100, value));
  const fill = {
    default: "holo-fill",
    blue: "bg-blue",
    green: "bg-green",
    amber: "bg-amber",
    red: "bg-red",
  }[tone];
  return (
    <div
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
      aria-label={label}
      className={cn("h-1.5 w-full overflow-hidden rounded-full bg-subtle", className)}
    >
      <div className={cn("h-full rounded-full transition-[width] duration-500", fill)} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className,
}: {
  icon?: LucideIcon;
  title: string;
  description?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-lg border border-dashed border-border-strong px-6 py-14 text-center",
        className,
      )}
    >
      {Icon && (
        <div className="mb-4 flex size-10 items-center justify-center rounded-lg border border-border bg-surface shadow-sm">
          <Icon className="size-5 text-muted-foreground" />
        </div>
      )}
      <p className="text-sm font-medium">{title}</p>
      {description && <p className="mt-1 max-w-sm text-[13px] text-muted-foreground">{description}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Callout({
  tone = "gray",
  icon: Icon,
  title,
  children,
  className,
  action,
}: {
  tone?: "gray" | "blue" | "amber" | "red" | "green" | "purple";
  icon?: LucideIcon;
  title?: React.ReactNode;
  children?: React.ReactNode;
  className?: string;
  action?: React.ReactNode;
}) {
  const tones = {
    gray: "border-border bg-surface text-foreground [&_.ic]:text-muted-foreground",
    blue: "border-blue-border bg-blue-bg [&_.ic]:text-blue",
    amber: "border-amber-border bg-amber-bg [&_.ic]:text-amber",
    red: "border-red-border bg-red-bg [&_.ic]:text-red",
    green: "border-green-border bg-green-bg [&_.ic]:text-green",
    purple: "border-purple-border bg-purple-bg [&_.ic]:text-purple",
  };
  return (
    <div className={cn("flex gap-3 rounded-lg border px-4 py-3 text-[13px]", tones[tone], className)}>
      {Icon && <Icon className="ic mt-0.5 size-4 shrink-0" />}
      <div className="min-w-0 flex-1">
        {title && <p className="font-medium text-foreground">{title}</p>}
        {children && <div className={cn("text-muted-foreground", title && "mt-0.5")}>{children}</div>}
      </div>
      {action && <div className="shrink-0 self-center">{action}</div>}
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
  eyebrow,
  className,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  eyebrow?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between", className)}>
      <div className="min-w-0">
        {eyebrow && <div className="mb-2">{eyebrow}</div>}
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1.5 max-w-2xl text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Stat({
  label,
  value,
  hint,
  icon: Icon,
  className,
  tone,
}: {
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  icon?: LucideIcon;
  className?: string;
  tone?: "default" | "good" | "bad";
}) {
  return (
    <div className={cn("rounded-lg border border-border bg-card p-4 shadow-sm", className)}>
      <div className="flex items-center justify-between gap-2">
        <p className="text-[13px] text-muted-foreground">{label}</p>
        {Icon && <Icon className="size-4 text-faint" />}
      </div>
      <p
        className={cn(
          "tabular mt-2 text-2xl font-semibold tracking-tight",
          tone === "good" && "text-green",
          tone === "bad" && "text-red",
        )}
      >
        {value}
      </p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

export function StatusDot({ tone, pulse }: { tone: "green" | "amber" | "red" | "gray" | "blue"; pulse?: boolean }) {
  const color = { green: "bg-green", amber: "bg-amber", red: "bg-red", gray: "bg-faint", blue: "bg-blue" }[tone];
  const glow = {
    green: "shadow-[0_0_8px_var(--green)]",
    amber: "shadow-[0_0_8px_var(--amber)]",
    red: "shadow-[0_0_8px_var(--red)]",
    gray: "",
    blue: "shadow-[0_0_8px_var(--blue)]",
  }[tone];
  return (
    <span className="relative inline-flex size-2 shrink-0">
      {pulse && <span className={cn("absolute inset-0 animate-ping rounded-full opacity-60", color)} />}
      <span className={cn("relative inline-flex size-2 rounded-full", color, glow)} />
    </span>
  );
}

export function KeyValue({ items, className }: { items: { label: string; value: React.ReactNode }[]; className?: string }) {
  return (
    <dl className={cn("grid gap-x-6 gap-y-3 text-[13px] sm:grid-cols-[auto_1fr]", className)}>
      {items.map((it) => (
        <React.Fragment key={it.label}>
          <dt className="text-muted-foreground">{it.label}</dt>
          <dd className="min-w-0 break-words font-medium">{it.value}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

export function CodeBlock({ value, className }: { value: unknown; className?: string }) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return (
    <pre
      className={cn(
        "scrollbar-thin max-h-80 overflow-auto rounded-md border border-border bg-surface p-3 font-mono text-xs leading-relaxed text-foreground",
        className,
      )}
    >
      {text}
    </pre>
  );
}
