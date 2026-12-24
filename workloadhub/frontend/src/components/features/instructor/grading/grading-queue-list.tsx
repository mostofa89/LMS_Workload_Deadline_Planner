"use client";

// Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)

import { useMemo, useState } from "react";
import { FileText, UserRound } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { GradingQueueItem } from "@/types";
import { cn } from "@/lib/utils";
import { initialsOf, QueueStatusBadge, queueViewStatus, timeAgo, LateBadge } from "../instructor-shared";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";

// ============================================================
// Grading queue list — filterable, selectable submission rows
// (left pane of the grading workspace).
// ============================================================

export type QueueFilter = "all" | "ungraded" | "draft" | "late" | "approved";

export function GradingQueueList({
  items, selectedId, onSelect,
}: {
  items: GradingQueueItem[];
  selectedId: string | null;
  onSelect: (submissionId: string) => void;
}) {
  const [filter, setFilter] = useState<QueueFilter>("all");
  const [search, setSearch] = useState("");

  const counts = useMemo(
    () => ({
      all: items.length,
      ungraded: items.filter((g) => queueViewStatus(g) === "ungraded").length,
      draft: items.filter((g) => queueViewStatus(g) === "draft").length,
      late: items.filter((g) => g.late).length,
      approved: items.filter((g) => queueViewStatus(g) === "approved").length,
    }),
    [items],
  );

  const filtered = useMemo(() => {
    return items
      .filter((g) => {
        if (filter === "ungraded") return queueViewStatus(g) === "ungraded";
        if (filter === "draft") return queueViewStatus(g) === "draft";
        if (filter === "late") return g.late;
        if (filter === "approved") return queueViewStatus(g) === "approved";
        return true;
      })
      .filter((g) => matchesSearch(search, g.studentName, g.assignmentTitle));
  }, [items, filter, search]);
  const paged = usePagination(filtered, `${search}|${filter}`);

  return (
    <div className="flex h-full flex-col gap-3">
      <SearchInput value={search} onChange={setSearch} placeholder="Search student or assignment…" size="md" />

      <Tabs value={filter} onValueChange={(v) => setFilter(v as QueueFilter)}>
        <TabsList className="grid h-8 w-full grid-cols-5 bg-muted/70 p-0.5">
          {(["all", "ungraded", "draft", "late", "approved"] as QueueFilter[]).map((f) => (
            <TabsTrigger key={f} value={f} className="h-7 px-1 text-[11px] capitalize">
              {f}
              <span className="ml-1 hidden text-[10px] text-muted-foreground sm:inline">{counts[f]}</span>
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      <div className="-mx-1 max-h-[560px] flex-1 space-y-2 overflow-y-auto scroll-slim px-1">
        {filtered.length === 0 ? (
          <EmptyState
            icon={UserRound}
            title="Nothing here"
            description="No submissions match this filter right now."
            className="py-8"
          />
        ) : (
          paged.items.map((g) => {
            const selected = g.submissionId === selectedId;
            return (
              <button
                key={g.submissionId}
                onClick={() => onSelect(g.submissionId)}
                className={cn(
                  "w-full rounded-lg border p-3 text-left transition-all",
                  selected
                    ? "border-brand/60 bg-brand-soft/50 shadow-card"
                    : "border-border/60 bg-card hover:border-border hover:shadow-card-hover",
                )}
                aria-pressed={selected}
              >
                <div className="flex items-start gap-2.5">
                  <div
                    className={cn(
                      "flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold",
                      selected ? "bg-brand text-white" : "bg-brand-soft text-brand",
                    )}
                  >
                    {initialsOf(g.studentName)}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                      <p className="truncate text-[13px] font-medium text-foreground">{g.studentName}</p>
                      <span className="text-[10px] text-muted-foreground">{g.studentId}</span>
                      {g.late && <LateBadge lateByHours={g.lateByHours} penalty={g.penalty} />}
                    </div>
                    <p className="truncate text-[11px] text-muted-foreground">{g.assignmentTitle}</p>
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                      <span className="rounded-md bg-navy-soft px-1.5 py-0.5 text-[10px] font-medium text-foreground">{g.courseCode}</span>
                      <span className="inline-flex min-w-0 items-center gap-1 rounded-md bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                        <FileText className="h-3 w-3 shrink-0" />
                        <span className="max-w-[120px] truncate">{g.fileName}</span>
                      </span>
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <QueueStatusBadge item={g} />
                    <span className="text-[10px] text-muted-foreground">{timeAgo(g.submittedAt)}</span>
                  </div>
                </div>
              </button>
            );
          })
        )}
        <PaginationBar {...paged} onPageChange={paged.setPage} noun="submissions" />
      </div>
    </div>
  );
}
