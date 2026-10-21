import { cn } from "@/lib/utils";

/** EduTriage mark: one question branching into three routed outcomes. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("size-8 shrink-0", className)} aria-hidden>
      <rect width="32" height="32" rx="9" className="fill-primary" />
      <path
        d="M9 9h6.5M9 9v14M9 16h9.5M9 23h14"
        className="stroke-primary-foreground"
        strokeWidth="2.4"
        strokeLinecap="round"
        fill="none"
      />
      <circle cx="22.5" cy="9" r="2.4" className="fill-primary-foreground" />
      <circle cx="21.5" cy="16" r="2.4" className="fill-primary-foreground" />
    </svg>
  );
}

export function Logo({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <LogoMark />
      {!compact && <span className="text-base font-medium tracking-tight">EduTriage</span>}
    </span>
  );
}
