import * as React from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { cn } from "@/lib/utils";

export const SERIES_COLORS = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)", "var(--chart-6)"];

const axis = { stroke: "var(--border)", tick: { fill: "var(--muted-foreground)", fontSize: 11 }, tickLine: false };

const tooltipProps = {
  cursor: { stroke: "var(--border-strong)", fill: "var(--hover)" },
  contentStyle: {
    background: "var(--popover)",
    border: "1px solid var(--border)",
    borderRadius: 8,
    fontSize: 12,
    boxShadow: "var(--shadow-md)",
    color: "var(--foreground)",
    backdropFilter: "blur(16px) saturate(160%)",
  },
  labelStyle: { color: "var(--muted-foreground)", marginBottom: 4 },
  itemStyle: { padding: 0 },
};

export interface Series {
  key: string;
  name: string;
  color?: string;
}

function ChartLegend({ series }: { series: Series[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {series.map((s, i) => (
        <li key={s.key} className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm" style={{ background: s.color ?? SERIES_COLORS[i % SERIES_COLORS.length] }} />
          {s.name}
        </li>
      ))}
    </ul>
  );
}

export function RiskCoverageChart({
  data,
  series,
  height = 280,
  className,
}: {
  data: Record<string, number>[];
  series: Series[];
  height?: number;
  className?: string;
}) {
  return (
    <div className={cn("grid gap-3", className)}>
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 18, left: 0 }}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
          <XAxis
            dataKey="coverage"
            type="number"
            domain={[0.1, 1]}
            ticks={[0.2, 0.4, 0.6, 0.8, 1]}
            tickFormatter={(v: number) => `${Math.round(v * 100)}%`}
            label={{ value: "Coverage (share of questions answered)", position: "insideBottom", offset: -10, fill: "var(--muted-foreground)", fontSize: 11 }}
            {...axis}
          />
          <YAxis tickFormatter={(v: number) => `${Math.round(v * 100)}%`} width={44} {...axis} />
          <Tooltip
            {...tooltipProps}
            labelFormatter={(v) => `Coverage ${Math.round(Number(v) * 100)}%`}
            formatter={(v, name) => [`${(Number(v) * 100).toFixed(1)}%`, series.find((s) => s.key === name)?.name ?? String(name)]}
          />
          {series.map((s, i) => (
            <Line
              key={s.key}
              type="monotone"
              dataKey={s.key}
              stroke={s.color ?? SERIES_COLORS[i % SERIES_COLORS.length]}
              strokeWidth={2}
              dot={false}
              activeDot={{ r: 4, strokeWidth: 0 }}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <ChartLegend series={series} />
    </div>
  );
}

export function GroupedBarChart({
  data,
  xKey,
  series,
  height = 260,
  percent,
  stacked,
  xFormatter,
  className,
}: {
  data: Record<string, number | string>[];
  xKey: string;
  series: Series[];
  height?: number;
  percent?: boolean;
  stacked?: boolean;
  xFormatter?: (v: string) => string;
  className?: string;
}) {
  return (
    <div className={cn("grid gap-3", className)}>
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 0 }} barGap={2}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey={xKey} tickFormatter={xFormatter} interval={0} {...axis} />
          <YAxis
            width={44}
            tickFormatter={(v: number) => (percent ? `${Math.round(v * 100)}%` : String(v))}
            domain={percent && !stacked ? [0, 1] : undefined}
            {...axis}
          />
          <Tooltip
            {...tooltipProps}
            labelFormatter={(v) => (xFormatter ? xFormatter(String(v)) : String(v))}
            formatter={(v, name) => [percent ? `${(Number(v) * 100).toFixed(1)}%` : String(v), series.find((s) => s.key === name)?.name ?? String(name)]}
          />
          {series.map((s, i) => (
            <Bar
              key={s.key}
              dataKey={s.key}
              stackId={stacked ? "a" : undefined}
              fill={s.color ?? SERIES_COLORS[i % SERIES_COLORS.length]}
              radius={stacked ? 0 : [3, 3, 0, 0]}
              maxBarSize={36}
              isAnimationActive={false}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
      <ChartLegend series={series} />
    </div>
  );
}

export function StackedAreaChart({
  data,
  xKey,
  series,
  height = 240,
  xFormatter,
}: {
  data: Record<string, number | string>[];
  xKey: string;
  series: Series[];
  height?: number;
  xFormatter?: (v: string) => string;
}) {
  return (
    <div className="grid gap-3">
      <ResponsiveContainer width="100%" height={height}>
        <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 0 }}>
          <defs>
            {series.map((s, i) => (
              <linearGradient key={s.key} id={`grad-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={s.color ?? SERIES_COLORS[i]} stopOpacity={0.35} />
                <stop offset="100%" stopColor={s.color ?? SERIES_COLORS[i]} stopOpacity={0.04} />
              </linearGradient>
            ))}
          </defs>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey={xKey} tickFormatter={xFormatter} minTickGap={24} {...axis} />
          <YAxis width={36} {...axis} />
          <Tooltip {...tooltipProps} labelFormatter={(v) => (xFormatter ? xFormatter(String(v)) : String(v))} />
          {series.map((s, i) => (
            <Area
              key={s.key}
              type="monotone"
              dataKey={s.key}
              name={s.name}
              stackId="a"
              stroke={s.color ?? SERIES_COLORS[i]}
              strokeWidth={1.5}
              fill={`url(#grad-${s.key})`}
              isAnimationActive={false}
            />
          ))}
          <Legend content={() => null} />
        </AreaChart>
      </ResponsiveContainer>
      <ChartLegend series={series} />
    </div>
  );
}

/** Horizontal bar list (label, count) — used for insights and label distributions. */
export function BarList({ items, color = "var(--chart-1)", format }: { items: { label: string; count: number; detail?: string }[]; color?: string; format?: (n: number) => string }) {
  const max = Math.max(1, ...items.map((i) => i.count));
  return (
    <ul className="grid gap-2.5">
      {items.map((it) => (
        <li key={it.label} className="grid gap-1">
          <div className="flex items-baseline justify-between gap-3 text-[13px]">
            <span className="truncate font-medium">{it.label}</span>
            <span className="tabular shrink-0 font-mono text-xs text-muted-foreground">{format ? format(it.count) : it.count}</span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-subtle">
            <div className="h-full rounded-full" style={{ width: `${(it.count / max) * 100}%`, background: color }} />
          </div>
          {it.detail && <span className="text-xs text-faint">{it.detail}</span>}
        </li>
      ))}
    </ul>
  );
}

export function ChartCard({ title, description, children, action, className }: { title: string; description?: string; children: React.ReactNode; action?: React.ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-lg border border-border bg-background p-5 shadow-sm", className)}>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold tracking-tight">{title}</h2>
          {description && <p className="mt-0.5 text-[13px] text-muted-foreground">{description}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}
