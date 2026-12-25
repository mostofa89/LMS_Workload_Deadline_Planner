"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { cn } from "@/lib/utils";

interface ChartCardProps {
  title: string;
  description?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  contentClassName?: string;
}

export function ChartCard({ title, description, actions, children, className, contentClassName }: ChartCardProps) {
  return (
    <div className={cn("flex flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card", className)}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          {description && <p className="mt-0.5 text-xs text-muted-foreground">{description}</p>}
        </div>
        {actions && <div className="flex items-center gap-1.5">{actions}</div>}
      </div>
      <div className={cn("mt-4 flex-1", contentClassName)}>{children}</div>
    </div>
  );
}

export function ChartTooltipContainer({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-border/70 bg-popover px-3 py-2 shadow-lg">
      {children}
    </div>
  );
}
