"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { ChevronLeft, ChevronRight } from "lucide-react";
import { pageWindow } from "@/lib/pagination";
import { cn } from "@/lib/utils";

// ============================================================
// Page controls shared by every paginated list and table:
// "Showing 11–20 of 47" · ‹ 1 2 3 › . Hidden when everything fits.
// ============================================================

export function PaginationBar({
  page, pageCount, total, from, to, onPageChange, noun = "items", className,
}: {
  page: number;
  pageCount: number;
  total: number;
  from: number;
  to: number;
  onPageChange: (page: number) => void;
  /** What the list holds, for the summary ("users", "roles"…). */
  noun?: string;
  className?: string;
}) {
  if (pageCount <= 1) return null;
  const btn = "flex h-7 min-w-7 items-center justify-center rounded-md border border-border/70 px-2 text-xs font-medium transition-colors disabled:pointer-events-none disabled:opacity-40";
  return (
    <nav aria-label="Pagination" className={cn("flex flex-wrap items-center justify-between gap-3 px-1 py-2.5", className)}>
      <p className="text-[11px] text-muted-foreground" aria-live="polite">
        Showing <span className="font-medium text-foreground">{from}–{to}</span> of <span className="font-medium text-foreground">{total}</span> {noun}
      </p>
      <div className="flex items-center gap-1">
        <button type="button" className={cn(btn, "hover:bg-muted")} disabled={page <= 1} onClick={() => onPageChange(page - 1)} aria-label="Previous page">
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>
        {pageWindow(page, pageCount).map((p, i) =>
          p === null ? (
            <span key={`gap-${i}`} className="px-1 text-xs text-muted-foreground">…</span>
          ) : (
            <button
              key={p}
              type="button"
              onClick={() => onPageChange(p)}
              aria-label={`Page ${p}`}
              aria-current={p === page ? "page" : undefined}
              className={cn(btn, p === page ? "border-transparent bg-btn text-white" : "hover:bg-muted")}
            >
              {p}
            </button>
          ),
        )}
        <button type="button" className={cn(btn, "hover:bg-muted")} disabled={page >= pageCount} onClick={() => onPageChange(page + 1)} aria-label="Next page">
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>
    </nav>
  );
}
