"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { TrendingDown, TrendingUp, Minus } from "lucide-react";

interface StatCardProps {
  label: string;
  value: string | number;
  icon: LucideIcon;
  /** Tailwind color classes for the icon tile, e.g. "bg-brand-soft text-brand" */
  iconClassName?: string;
  /** Optional delta vs previous period, in percentage points */
  delta?: number;
  deltaLabel?: string;
  footer?: React.ReactNode;
  className?: string;
  onClick?: () => void;
}

export function StatCard({
  label, value, icon: Icon, iconClassName, delta, deltaLabel, footer, className, onClick,
}: StatCardProps) {
  return (
    <div
      className={cn(
        "stat-card group relative flex h-full flex-col overflow-hidden rounded-xl border border-border/70 bg-card p-4 shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:shadow-card-hover",
        onClick && "cursor-pointer",
        className,
      )}
      onClick={onClick}
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={onClick ? (e) => e.key === "Enter" && onClick() : undefined}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-xs font-medium text-muted-foreground">{label}</p>
          <p className="mt-1.5 text-[26px] font-bold leading-none tracking-tight text-foreground tabular-nums">{value}</p>
        </div>
        <div className={cn("flex h-10 w-10 shrink-0 items-center justify-center rounded-xl transition-transform duration-200 group-hover:scale-105", iconClassName ?? "bg-brand-soft text-brand")}>
          <Icon className="h-4.5 w-4.5" size={18} />
        </div>
      </div>
      {(delta !== undefined || footer) && (
        <div className="mt-3 flex items-center gap-1.5">
          {delta !== undefined && (
            <span
              className={cn(
                "inline-flex items-center gap-0.5 rounded-full px-1.5 py-0.5 text-[11px] font-medium",
                delta > 0 ? "bg-success-soft text-success" : delta < 0 ? "bg-danger-soft text-danger" : "bg-muted text-muted-foreground",
              )}
            >
              {delta > 0 ? <TrendingUp className="h-3 w-3" /> : delta < 0 ? <TrendingDown className="h-3 w-3" /> : <Minus className="h-3 w-3" />}
              {delta > 0 ? "+" : ""}{delta}%
            </span>
          )}
          {deltaLabel && <span className="truncate text-[11px] text-muted-foreground">{deltaLabel}</span>}
        </div>
      )}
      {footer}
    </div>
  );
}
