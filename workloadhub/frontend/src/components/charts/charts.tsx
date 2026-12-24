"use client";

// Shared — used by several features (not tied to one of F1–F25)

import {
  Area, AreaChart, Bar, BarChart, Cell, Legend, Line, LineChart, Pie, PieChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import type { TooltipProps } from "recharts";
import type { NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";
import { ChartTooltipContainer } from "./chart-card";

// ============================================================
// Reusable Recharts building blocks tuned to the design system
// ============================================================

// Theme tokens, so charts follow light and dark mode.
const AXIS_COLOR = "var(--muted-foreground)";
const AXIS = { axisLine: false, tickLine: false, tick: { fill: AXIS_COLOR, fontSize: 11 } } as const;
const LINE_CURSOR = { stroke: "var(--muted-foreground)", strokeDasharray: "4 4" };

// One tooltip for every multi-series chart: the x label, then each series with its colour dot.
function seriesTooltip(valueFormatter: ((v: number) => string) | undefined, dot: "rounded-full" | "rounded-sm") {
  return function SeriesTooltip({ active, payload, label }: TooltipProps<ValueType, NameType>) {
    if (!active || !payload?.length) return null;
    return (
      <ChartTooltipContainer>
        <p className="text-xs font-semibold text-foreground">{label}</p>
        {payload.map((p) => (
          <p key={String(p.dataKey)} className="mt-1 flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <span className={`h-2 w-2 ${dot}`} style={{ background: p.color }} />
            {p.name}: <span className="font-medium text-foreground">{valueFormatter ? valueFormatter(p.value as number) : p.value}</span>
          </p>
        ))}
      </ChartTooltipContainer>
    );
  };
}

interface SeriesDef {
  key: string;
  color: string;
  label?: string;
}

export function AreaTrendChart({
  data, xKey, series, height = 220, valueFormatter,
}: {
  data: Record<string, unknown>[];
  xKey: string;
  series: SeriesDef[];
  height?: number;
  valueFormatter?: (v: number) => string;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
        <defs>
          {series.map((s) => (
            <linearGradient key={s.key} id={`grad-${s.key}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={s.color} stopOpacity={0.25} />
              <stop offset="100%" stopColor={s.color} stopOpacity={0.02} />
            </linearGradient>
          ))}
        </defs>
        <XAxis dataKey={xKey} {...AXIS} />
        <YAxis {...AXIS} width={44} />
        <Tooltip cursor={LINE_CURSOR} content={seriesTooltip(valueFormatter, "rounded-full")} />
        {series.map((s) => (
          <Area
            key={s.key} type="monotone" dataKey={s.key} name={s.label ?? s.key}
            stroke={s.color} strokeWidth={2} fill={`url(#grad-${s.key})`}
            animationDuration={900} dot={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--card)" }}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function MultiLineChart({
  data, xKey, series, height = 220, valueFormatter,
}: {
  data: Record<string, unknown>[];
  xKey: string;
  series: SeriesDef[];
  height?: number;
  valueFormatter?: (v: number) => string;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
        <XAxis dataKey={xKey} {...AXIS} />
        <YAxis {...AXIS} width={44} />
        <Tooltip cursor={LINE_CURSOR} content={seriesTooltip(valueFormatter, "rounded-full")} />
        {series.map((s) => (
          <Line
            key={s.key} type="monotone" dataKey={s.key} name={s.label ?? s.key}
            stroke={s.color} strokeWidth={2} dot={false} animationDuration={900}
            activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--card)" }}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

export function GroupedBarChart({
  data, xKey, series, height = 220, stacked = false, valueFormatter, layout = "horizontal",
}: {
  data: Record<string, unknown>[];
  xKey: string;
  series: SeriesDef[];
  height?: number;
  stacked?: boolean;
  valueFormatter?: (v: number) => string;
  layout?: "horizontal" | "vertical";
}) {
  const vertical = layout === "vertical";
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout={layout} margin={{ top: 6, right: 8, left: vertical ? 8 : -18, bottom: 0 }} barCategoryGap={vertical ? "28%" : "30%"}>
        {vertical ? (
          <>
            <XAxis type="number" {...AXIS} />
            <YAxis type="category" dataKey={xKey} {...AXIS} width={78} />
          </>
        ) : (
          <>
            <XAxis dataKey={xKey} {...AXIS} />
            <YAxis {...AXIS} width={44} />
          </>
        )}
        <Tooltip cursor={{ fill: "rgba(148,163,184,0.08)" }} content={seriesTooltip(valueFormatter, "rounded-sm")} />
        {series.map((s) => (
          <Bar
            key={s.key} dataKey={s.key} name={s.label ?? s.key} fill={s.color}
            stackId={stacked ? "stack" : undefined} radius={vertical ? [0, 4, 4, 0] : [4, 4, 0, 0]}
            animationDuration={800} maxBarSize={vertical ? 18 : 34}
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

interface DonutDatum {
  name: string;
  value: number;
  color: string;
}

export function DonutChart({
  data, height = 220, innerRadius = 62, outerRadius = 88, unit = "",
}: {
  data: DonutDatum[];
  height?: number;
  innerRadius?: number;
  outerRadius?: number;
  unit?: string;
}) {
  const total = data.reduce((s, d) => s + d.value, 0);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <PieChart>
        <Pie
          data={data} dataKey="value" nameKey="name" innerRadius={innerRadius} outerRadius={outerRadius}
          paddingAngle={2} strokeWidth={2} stroke="var(--card)" animationDuration={800}
        >
          {data.map((d, i) => (
            <Cell key={i} fill={d.color} />
          ))}
        </Pie>
        <Tooltip
          content={({ active, payload }) =>
            active && payload?.length ? (
              <ChartTooltipContainer>
                <p className="text-xs font-semibold text-foreground">{payload[0].name}</p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  {payload[0].value}{unit} · {total ? Math.round(((payload[0].value as number) / total) * 100) : 0}%
                </p>
              </ChartTooltipContainer>
            ) : null
          }
        />
      </PieChart>
    </ResponsiveContainer>
  );
}

export function SimpleLegend({ items }: { items: { label: string; color: string; value?: string }[] }) {
  return (
    <ul className="space-y-2">
      {items.map((it, i) => (
        // Labels can repeat (two sections of the same course), so the index keeps keys unique.
        <li key={`${it.label}-${i}`} className="flex items-center justify-between gap-3 text-xs">
          <span className="flex min-w-0 items-center gap-2">
            <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: it.color }} />
            <span className="truncate text-muted-foreground">{it.label}</span>
          </span>
          {it.value !== undefined && <span className="font-medium text-foreground">{it.value}</span>}
        </li>
      ))}
    </ul>
  );
}
