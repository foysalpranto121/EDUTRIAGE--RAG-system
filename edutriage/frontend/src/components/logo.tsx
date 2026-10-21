import * as React from "react";
import { cn } from "@/lib/utils";

/** EduTriage mark: one question branching into three routed outcomes, on a holographic tile. */
export function LogoMark({ className }: { className?: string }) {
  const id = React.useId();
  return (
    <svg
      viewBox="0 0 32 32"
      className={cn("size-8 shrink-0 drop-shadow-[0_0_10px_rgba(139,92,246,0.4)]", className)}
      aria-hidden
    >
      <defs>
        <linearGradient id={`${id}-holo`} x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#22d3ee" />
          <stop offset="0.5" stopColor="#7c3aed" />
          <stop offset="1" stopColor="#ec4899" />
        </linearGradient>
        <linearGradient id={`${id}-sheen`} x1="0" y1="0" x2="0" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#fff" stopOpacity="0.35" />
          <stop offset="0.55" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill={`url(#${id}-holo)`} />
      <rect x="0.5" y="0.5" width="31" height="31" rx="8.5" fill={`url(#${id}-sheen)`} stroke="#fff" strokeOpacity="0.35" />
      <path d="M9 9h6.5M9 9v14M9 16h9.5M9 23h14" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" fill="none" />
      <circle cx="22.5" cy="9" r="2.4" fill="#fff" />
      <circle cx="21.5" cy="16" r="2.4" fill="#fff" />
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
