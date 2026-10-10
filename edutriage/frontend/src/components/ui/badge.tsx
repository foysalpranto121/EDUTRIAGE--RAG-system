import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border font-medium leading-none [&_svg]:size-3 [&_svg]:shrink-0",
  {
    variants: {
      tone: {
        gray: "border-border bg-subtle text-muted-foreground",
        blue: "border-blue-border bg-blue-bg text-blue",
        green: "border-green-border bg-green-bg text-green",
        amber: "border-amber-border bg-amber-bg text-amber",
        red: "border-red-border bg-red-bg text-red",
        purple: "border-purple-border bg-purple-bg text-purple",
        outline: "border-border bg-background text-foreground",
        solid: "border-transparent bg-primary text-primary-foreground",
      },
      size: {
        sm: "h-5 px-2 text-[11px]",
        md: "h-6 px-2.5 text-xs",
      },
    },
    defaultVariants: { tone: "gray", size: "sm" },
  },
);

const dotColor: Record<string, string> = {
  gray: "bg-faint",
  blue: "bg-blue",
  green: "bg-green",
  amber: "bg-amber",
  red: "bg-red",
  purple: "bg-purple",
  outline: "bg-foreground",
  solid: "bg-primary-foreground",
};

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {
  dot?: boolean;
  pulse?: boolean;
}

export function Badge({ className, tone, size, dot, pulse, children, ...props }: BadgeProps) {
  return (
    <span className={cn(badgeVariants({ tone, size }), className)} {...props}>
      {dot && (
        <span
          className={cn("size-1.5 rounded-full", dotColor[tone ?? "gray"], pulse && "animate-pulse-dot")}
          aria-hidden
        />
      )}
      {children}
    </span>
  );
}

export { badgeVariants };
