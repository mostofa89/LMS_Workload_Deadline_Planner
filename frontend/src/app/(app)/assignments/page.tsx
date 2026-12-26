"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
// Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AlarmClock, AlertTriangle, ClipboardList, Clock, Hourglass, Inbox } from "lucide-react";
import { PageHeader, SectionTitle } from "@/components/common/page-header";
import { StatCard } from "@/components/common/stat-card";
import { EmptyState, StatCardSkeletons } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { AssignmentCard } from "@/components/features/assignments/assignment-card";
import { AssignmentCardSkeleton } from "@/components/features/assignments/shared";
import type { Assignment, AssignmentStatus } from "@/types";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";
import { CourseSelect } from "@/components/common/course-select";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// /assignments — listing with search, course filter, sort,
// status tabs (with counts) and responsive card grid.
// ============================================================

type TabKey = "all" | AssignmentStatus;
type SortKey = "due" | "priority" | "effort";

const TABS: { key: TabKey; label: string }[] = [
  { key: "all", label: "All" },
  { key: "pending", label: "Pending" },
  { key: "submitted", label: "Submitted" },
  { key: "graded", label: "Graded" },
  { key: "overdue", label: "Overdue" },
];

const PRIORITY_RANK: Record<Assignment["priority"], number> = {
  critical: 4, high: 3, medium: 2, low: 1,
};

const EMPTY_BY_TAB: Record<TabKey, { title: string; description: string }> = {
  all: { title: "No assignments found", description: "Try adjusting your search or filters to find what you are looking for." },
  pending: { title: "Nothing pending", description: "No pending assignments match your current filters. Great work staying on top of things!" },
  submitted: { title: "No submitted work here", description: "Assignments you have submitted will appear in this tab." },
  graded: { title: "Nothing graded yet", description: "Graded assignments with marks and feedback will appear here." },
  overdue: { title: "No overdue work", description: "You are all caught up — no overdue assignments match your filters." },
};

export default function AssignmentsPage() {
  const [search, setSearch] = useState("");
  const [course, setCourse] = useState<string>("all");
  const [sort, setSort] = useState<SortKey>("due");
  const [tab, setTab] = useState<TabKey>("all");

  const { data: assignments, isLoading } = useQuery({
    queryKey: ["assignments"],
    queryFn: () => api.getAssignments(),
  });

  const courseOptions = useMemo(() => {
    if (!assignments) return [];
    const seen = new Map<string, { id: string; name: string }>();
    for (const a of assignments) seen.set(a.courseCode, { id: a.courseId, name: a.courseName });
    return Array.from(seen, ([code, c]) => ({ id: c.id, code, name: c.name }));
  }, [assignments]);

  const counts = useMemo(() => {
    const c: Record<TabKey, number> = { all: 0, pending: 0, submitted: 0, graded: 0, overdue: 0 };
    for (const a of filtered(assignments ?? [], search, course)) c[a.status] += 1;
    c.all = c.pending + c.submitted + c.graded + c.overdue;
    return c;
  }, [assignments, search, course]);

  const visible = useMemo(() => {
    const list = filtered(assignments ?? [], search, course).filter((a) => tab === "all" || a.status === tab);
    return list.sort((a, b) => {
      if (sort === "due") return new Date(a.dueAt).getTime() - new Date(b.dueAt).getTime();
      if (sort === "priority") return PRIORITY_RANK[b.priority] - PRIORITY_RANK[a.priority];
      return b.estimatedHours - a.estimatedHours;
    });
  }, [assignments, search, course, sort, tab]);
  const paged = usePagination(visible, `${search}|${course}|${sort}|${tab}`);

  const dueSoonCount = useMemo(
    () =>
      (assignments ?? []).filter((a) => {
        if (a.status !== "pending") return false;
        return new Date(a.dueAt).getTime() - Date.now() < 48 * 3600000;
      }).length,
    [assignments],
  );

  const overdueCount = (assignments ?? []).filter((a) => a.status === "overdue").length;
  const totalEffort = (assignments ?? [])
    .filter((a) => a.status === "pending")
    .reduce((sum, a) => sum + a.estimatedHours, 0);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Assignments"
        subtitle={
          assignments
            ? `${assignments.length} assignments — ${counts.pending} pending, ${counts.submitted} submitted, ${counts.graded} graded, ${counts.overdue} overdue`
            : "Loading your workload…"
        }
        actions={
          <Button asChild className="bg-brand text-white hover:bg-brand/90">
            <Link href="/extensions">
              <Hourglass className="h-4 w-4" />
              Request Extension
            </Link>
          </Button>
        }
      />

      {/* KPI row */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {isLoading || !assignments ? (
          <StatCardSkeletons count={4} />
        ) : (
          <>
            <StatCard label="Total assignments" value={assignments.length} icon={ClipboardList} iconClassName="bg-navy-soft text-foreground" />
            <StatCard label="Pending" value={countsByStatus(assignments, "pending")} icon={Clock} iconClassName="bg-warning-soft text-warning" />
            <StatCard label="Due within 48h" value={dueSoonCount} icon={AlarmClock} iconClassName="bg-info-soft text-info" />
            <StatCard label="Overdue" value={overdueCount} icon={AlertTriangle} iconClassName="bg-danger-soft text-danger" footer={<span className="text-[11px] text-muted-foreground">{totalEffort}h estimated effort remaining</span>} />
          </>
        )}
      </div>

      {/* Filters + tabs */}
      <FadeIn className="space-y-3">
        <div className="flex flex-col gap-2 md:flex-row md:items-center">
          <SearchInput value={search} onChange={setSearch} placeholder="Search by title or course…" label="Search assignments" size="lg" className="flex-1" />
          <div className="flex gap-2">
            <CourseSelect value={course} onValueChange={setCourse} courses={courseOptions} allOption valueKey="code" triggerClassName="w-full bg-card md:w-52" separator="—" ariaLabel="Filter by course" />
            <Select value={sort} onValueChange={(v) => setSort(v as SortKey)}>
              <SelectTrigger className="w-full bg-card md:w-44" aria-label="Sort assignments">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="due">Due date</SelectItem>
                <SelectItem value="priority">Priority</SelectItem>
                <SelectItem value="effort">Effort</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>

        <Tabs value={tab} onValueChange={(v) => setTab(v as TabKey)}>
          <TabsList className="h-9 w-full justify-start overflow-x-auto bg-card p-1 scroll-slim sm:w-auto">
            {TABS.map((t) => (
              <TabsTrigger key={t.key} value={t.key} className="gap-1.5 px-3 text-xs">
                {t.label}
                <span className="inline-flex h-4.5 min-w-4.5 items-center justify-center rounded-full bg-muted px-1 text-[10px] font-semibold text-muted-foreground">
                  {counts[t.key]}
                </span>
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </FadeIn>

      {/* Cards grid */}
      {isLoading || !assignments ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <AssignmentCardSkeleton key={i} />
          ))}
        </div>
      ) : visible.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title={EMPTY_BY_TAB[tab].title}
          description={EMPTY_BY_TAB[tab].description}
          action={
            tab === "all" ? (
              <Button
                variant="outline"
                className="bg-card"
                onClick={() => {
                  setSearch("");
                  setCourse("all");
                  setTab("all");
                }}
              >
                Clear filters
              </Button>
            ) : undefined
          }
        />
      ) : (
        <>
          <SectionTitle
            title={`${visible.length} ${tab === "all" ? "" : (TABS.find((t) => t.key === tab)?.label.toLowerCase() ?? "") + " "}assignment${visible.length === 1 ? "" : "s"}`}
            subtitle={`Sorted by ${sort === "due" ? "due date" : sort === "priority" ? "priority" : "estimated effort"}`}
          />
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {paged.items.map((a, i) => (
              <AssignmentCard key={a.id} assignment={a} index={i} />
            ))}
          </div>
          <PaginationBar {...paged} onPageChange={paged.setPage} noun="assignments" />
        </>
      )}
    </div>
  );
}

// ---------- helpers ----------

function filtered(list: Assignment[], search: string, course: string): Assignment[] {
  return list.filter((a) => course === "all" || a.courseCode === course)
    .filter((a) => matchesSearch(search, a.title, a.courseCode, a.courseName));
}

function countsByStatus(list: Assignment[], status: AssignmentStatus): number {
  return list.filter((a) => a.status === status).length;
}
