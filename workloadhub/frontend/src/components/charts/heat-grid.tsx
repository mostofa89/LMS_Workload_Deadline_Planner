"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { HEAT_LEVELS, heatFill, heatStep, heatText } from "./heat-scale";
import { cn } from "@/lib/utils";

// ============================================================
// Heat grid: one row per item (course, …) and one column per period (weekday, month, …).
// Every cell is a rounded square, coloured on the shared five-step blue scale, with its value
// printed inside when there is room. The grid fills the card's width; cells stay square.
// The tooltip is drawn in a portal so a scrolling container can never clip it.
// Used by the Week and Year heatmaps (the Month view is CalendarHeatmap).
// ============================================================

export interface HeatGridRow {
  label: string;
  values: number[];
  /** Extra tooltip lines per column (e.g. the deadlines due then). */
  details?: (string[] | undefined)[];
}

export interface HeatGridColumn {
  /** Axis label, e.g. "Mon" or "Jan". */
  label: string;
  /** Sub-label under it, e.g. "12" (date). */
  sub?: string;
  /** Full name for tooltips and screen readers, e.g. "Monday 12 November". */
  full: string;
}

// ---------------------------------------------------------------- shared geometry
// Every heatmap view (Week, Month, Year) uses the same square: the size at which a label column
// plus twelve squares (the Year view's months) exactly fill the width. Week and Month use that same
// square for their seven columns and sit centred in the card.
// cqw = 1% of the scroll area's width (the element marked `@container`).
export const HEAT_LABEL = "clamp(3.5rem, 11cqw, 4.75rem)";
export const HEAT_GAP = "clamp(3px, 0.6cqw, 8px)";
export const HEAT_FIT = 12;
// …but never smaller than a readable, tappable square (on phones the Year view then scrolls sideways).
export const HEAT_CELL_MIN = "1.875rem";
export const HEAT_CELL = `max(${HEAT_CELL_MIN}, calc((100cqw - ${HEAT_LABEL} - ${HEAT_FIT} * ${HEAT_GAP}) / ${HEAT_FIT}))`;
export const heatTemplate = (columns: number) => `${HEAT_LABEL} repeat(${columns}, ${HEAT_CELL})`;

// Pinned label column (only when the grid scrolls sideways): solid card colour, stretched over the
// gaps between rows so squares scrolling underneath never show through.
const PINNED = { background: "var(--card)", boxShadow: `0 0 0 calc(${HEAT_GAP} / 2 + 0.5px) var(--card)` };

interface Tip { x: number; top: number; bottom: number; title: string; value: string; lines: string[] }

export function HeatGrid({
  rows, columns, highlight = -1, xLabel, yLabel, format = (v) => String(v), showValues = true,
  emptyMessage = "Nothing to show yet.", stretch = false, className,
}: {
  rows: HeatGridRow[];
  columns: HeatGridColumn[];
  /** Index of the column to mark as "now" (today / this month). */
  highlight?: number;
  xLabel: string;
  yLabel: string;
  format?: (value: number) => string;
  showValues?: boolean;
  emptyMessage?: string;
  /** Fill the card's width (columns share it; rows keep the Year square's height). Used by the Week view. */
  stretch?: boolean;
  className?: string;
}) {
  const [tip, setTip] = useState<Tip | null>(null);
  const max = Math.max(0, ...rows.flatMap((r) => r.values));
  const cols = columns.length;

  const show = (el: HTMLElement, title: string, value: string, lines: string[]) => {
    const r = el.getBoundingClientRect();
    setTip({ x: r.left + r.width / 2, top: r.top, bottom: r.bottom, title, value, lines });
  };

  const scroller = useRef<HTMLDivElement>(null);
  const [scrolls, setScrolls] = useState(false);
  // Whether the grid is wider than the card right now (Year view on a phone): pins the labels,
  // shows the scroll hint and opens at this month.
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const check = () => setScrolls(el.scrollWidth > el.clientWidth + 1);
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    return () => ro.disconnect();
  }, [cols, rows.length]);

  // A grid wider than the card (the Year view) opens scrolled so the highlighted column (this month)
  // is in view, instead of showing January's empty squares first.
  useEffect(() => {
    const el = scroller.current;
    if (!el || !scrolls || highlight < 0) return;
    const cell = el.querySelector<HTMLElement>(`[role="row"] [role="cell"]:nth-of-type(${highlight + 1})`);
    if (!cell) return;
    const box = el.getBoundingClientRect(), c = cell.getBoundingClientRect();
    el.scrollLeft += c.left - box.left - (box.width - c.width) / 2;
  }, [scrolls, highlight, rows.length]);

  if (rows.length === 0) return <p className="py-8 text-center text-xs text-muted-foreground">{emptyMessage}</p>;

  return (
    <figure className={cn("w-full", className)}>
      <div className="flex items-stretch gap-1.5">
        <div className="flex w-4 shrink-0 items-center justify-center" aria-hidden="true">
          <span className="-rotate-90 whitespace-nowrap text-[11px] font-medium text-muted-foreground">{yLabel}</span>
        </div>
        <div ref={scroller} className="@container min-w-0 flex-1 overflow-x-auto pb-1 scroll-slim" onScroll={() => setTip(null)}>
          <div role="table" aria-label={`${yLabel} by ${xLabel.toLowerCase()}`} className={cn("grid items-center", stretch ? "w-full" : "mx-auto w-max")}
            style={{ gridTemplateColumns: stretch ? `${HEAT_LABEL} repeat(${cols}, minmax(0, 1fr))` : heatTemplate(cols), gap: HEAT_GAP }}
          >
            {rows.map((row, r) => (
              <div key={`${row.label}-${r}`} role="row" className="contents">
                <div
                  role="rowheader"
                  className={cn("truncate pr-1.5 text-right text-[clamp(10px,1.1cqw,13px)] font-medium text-foreground/80", scrolls && "sticky left-0 z-10 self-stretch content-center")}
                  style={scrolls ? PINNED : undefined}
                  title={row.label}
                >
                  {row.label}
                </div>
                {row.values.map((v, c) => {
                  const step = heatStep(v, max);
                  const lines = row.details?.[c] ?? [];
                  const name = `${row.label}, ${columns[c].full}`;
                  return (
                    <div
                      key={c}
                      role="cell"
                      tabIndex={0}
                      aria-label={`${name}: ${format(v)}${lines.length ? `. ${lines.join("; ")}` : ""}`}
                      onMouseEnter={(e) => show(e.currentTarget, name, format(v), lines)}
                      onMouseLeave={() => setTip(null)}
                      onFocus={(e) => show(e.currentTarget, name, format(v), lines)}
                      onBlur={() => setTip(null)}
                      className={cn(
                        "flex items-end justify-end overflow-hidden rounded-[clamp(4px,0.7cqw,10px)] p-[clamp(3px,0.7cqw,10px)] outline-none transition-transform hover:scale-[1.04] focus-visible:ring-2 focus-visible:ring-ring",
                        c === highlight && "ring-2 ring-brand/70 ring-offset-1 ring-offset-card",
                      )}
                      style={{ background: heatFill(step), color: heatText(step), ...(stretch ? { height: HEAT_CELL } : { aspectRatio: "1" }) }}
                    >
                      {showValues && v > 0 && (
                        <span className="text-[clamp(9px,1.15cqw,15px)] font-semibold leading-none tabular-nums">{format(v)}</span>
                      )}
                    </div>
                  );
                })}
              </div>
            ))}
            {/* column axis */}
            <div aria-hidden="true" className={cn(scrolls && "sticky left-0 z-10 self-stretch")} style={scrolls ? PINNED : undefined} />
            {columns.map((col, c) => (
              <div key={col.full} aria-hidden="true" className="flex flex-col items-center pt-1 leading-tight">
                <span className={cn("text-[clamp(10px,1.1cqw,13px)] font-medium", c === highlight ? "font-bold text-brand" : "text-foreground/75")}>{col.label}</span>
                {col.sub && <span className={cn("text-[clamp(9px,0.95cqw,11px)]", c === highlight ? "text-brand" : "text-muted-foreground")}>{col.sub}</span>}
              </div>
            ))}
          </div>
          <p className="sticky left-0 mt-2 w-[100cqw] text-center text-[11px] font-medium text-muted-foreground" aria-hidden="true">{xLabel}</p>
        </div>
      </div>

      <HeatLegend format={format} max={max}>
        <span className="ml-auto">{scrolls ? "Scroll sideways for more · hover a square for details" : "Hover or tab to a cell for details"}</span>
      </HeatLegend>

      {tip && typeof document !== "undefined" &&
        createPortal(
          <div
            role="tooltip"
            className="pointer-events-none fixed z-[70] w-max max-w-64 rounded-md border border-border/70 bg-popover px-2.5 py-1.5 text-[11px] shadow-lg"
            style={(() => {
              // Centre on the cell, kept inside the screen; above it unless that would go under the top bar.
              const left = Math.min(Math.max(tip.x, 136), window.innerWidth - 136);
              const above = tip.top > 64 + 16 + 34 + 18 * Math.min(tip.lines.length, 6);
              return above
                ? { left, top: tip.top - 8, transform: "translate(-50%, -100%)" }
                : { left, top: tip.bottom + 8, transform: "translateX(-50%)" };
            })()}
          >
            <span className="block font-semibold text-foreground">{tip.title}</span>
            <span className="block text-muted-foreground">{tip.value}</span>
            {tip.lines.slice(0, 5).map((l) => <span key={l} className="block truncate text-foreground/80">• {l}</span>)}
            {tip.lines.length > 5 && <span className="block text-muted-foreground">+{tip.lines.length - 5} more</span>}
          </div>,
          document.body,
        )}
    </figure>
  );
}

// ---------------------------------------------------------------- column helpers

export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function monthColumns(year: number): HeatGridColumn[] {
  return MONTHS.map((m, i) => ({ label: m, full: new Date(year, i, 1).toLocaleString("en", { month: "long", year: "numeric" }) }));
}

/** Seven columns from a Monday (ISO date), labelled with weekday and day of month. */
export function weekColumns(weekStart: string): HeatGridColumn[] {
  const [y, m, d] = weekStart.split("-").map(Number);
  return Array.from({ length: 7 }, (_, i) => {
    const day = new Date(y, m - 1, d + i);
    return {
      label: day.toLocaleString("en", { weekday: "short" }),
      sub: day.toLocaleString("en", { day: "numeric", month: "short" }),
      full: day.toLocaleDateString("en", { weekday: "long", day: "numeric", month: "long" }),
    };
  });
}

export const localISO = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Monday of the week holding `d`. */
export function mondayOf(d: Date): string {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
  return localISO(x);
}

export function shiftWeek(weekStart: string, by: number): string {
  const [y, m, d] = weekStart.split("-").map(Number);
  return localISO(new Date(y, m - 1, d + 7 * by));
}

/** "Scale  low ▢▢▢▢▢ high" legend under a heatmap; `children` go on the right. */
export function HeatLegend({
  format, max, compact = false, children,
}: {
  format: (v: number) => string;
  max: number;
  compact?: boolean;
  children: React.ReactNode;
}) {
  return (
    <figcaption className={cn("mt-3 flex flex-wrap items-center gap-2 border-t border-border/60 pt-2.5 text-muted-foreground", compact ? "text-[9px]" : "text-[10px]")}>
      <span className="font-semibold uppercase tracking-wide">Scale</span>
      <span>{format(0)}</span>
      <span className="flex gap-0.5">
        {Array.from({ length: HEAT_LEVELS }, (_, i) => (
          <span key={i} className={cn("rounded-sm", compact ? "h-2.5 w-2.5" : "h-3.5 w-3.5")} style={{ background: heatFill(i) }} />
        ))}
      </span>
      <span>{format(max)}</span>
      {children}
    </figcaption>
  );
}
