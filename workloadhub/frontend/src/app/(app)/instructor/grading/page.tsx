"use client";

// Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { Suspense, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ClipboardCheck, FileEdit, Hourglass, ShieldCheck, Timer } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { assignedCourseIds } from "@/components/features/instructor/instructor-shared";
import { GradingQueueList } from "@/components/features/instructor/grading/grading-queue-list";
import { GradingPanel } from "@/components/features/instructor/grading/grading-panel";
import { CourseSelect } from "@/components/common/course-select";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// Grading workspace — KPI strip, filterable queue (left) and
// grading panel (right). TA-aware: restricted to assigned
// courses with a permission banner.
// ============================================================

const FALLBACK_TA_COURSES = [{ id: "c1", code: "CS-4021", name: "Machine Learning" }];

function GradingWorkspace() {
  const searchParams = useSearchParams();
  const { user } = useAuth();
  const isTa = user?.role === "teaching_assistant";

  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  const [selectedId, setSelectedId] = useState<string | null>(searchParams.get("s"));
  const [courseFilter, setCourseFilter] = useState("all");

  const courses = coursesQ.data ?? [];
  const assignedIds = isTa ? assignedCourseIds(user) : [];
  const assignedCourses = isTa
    ? courses.filter((c) => assignedIds.includes(c.id))
    : courses;
  const assignedCodes = useMemo(() => new Set(assignedCourses.map((c) => c.code)), [assignedCourses]);

  const items = useMemo(() => {
    let list = queueQ.data ?? [];
    if (isTa) list = list.filter((g) => assignedCodes.has(g.courseCode));
    else if (courseFilter !== "all") list = list.filter((g) => g.courseCode === courseFilter);
    return list;
  }, [queueQ.data, isTa, assignedCodes, courseFilter]);

  // derived selection: fall back to the first ungraded item when
  // the current selection is missing from the filtered queue
  const effectiveSelectedId = useMemo(() => {
    if (selectedId && items.some((g) => g.submissionId === selectedId)) return selectedId;
    const firstUngraded = items.find((g) => g.status === "ungraded") ?? items[0];
    return firstUngraded?.submissionId ?? null;
  }, [items, selectedId]);

  const ungraded = items.filter((g) => g.status === "ungraded").length;
  const graded = items.filter((g) => g.status === "graded");
  const turnaround = graded.length
    ? graded.reduce((s, g) => s + (g.gradedAt ? (new Date(g.gradedAt).getTime() - new Date(g.submittedAt).getTime()) / 86400000 : 0), 0) / graded.length
    : 0;
  const late = items.filter((g) => g.late).length;
  const selected = items.find((g) => g.submissionId === effectiveSelectedId);

  const taBannerCourses = assignedCourses.length > 0 ? assignedCourses : FALLBACK_TA_COURSES;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Grading workspace"
        subtitle={isTa ? `Teaching Assistant · ${user?.name ?? "TA"}` : "Instructor · review, mark and publish student work"}
        actions={
          !isTa && courses.length > 0 ? (
            <CourseSelect
              value={courseFilter}
              onValueChange={setCourseFilter}
              courses={courses}
              allOption
              valueKey="code"
              triggerClassName="h-9 w-[200px] bg-card text-xs"
              itemClassName="text-xs"
              separator="—"
            />
          ) : undefined
        }
      />

      {isTa && (
        <div className="flex items-start gap-2.5 rounded-xl border border-info/25 bg-info-soft px-4 py-3">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-info" />
          <p className="text-xs leading-relaxed text-info">
            <span className="font-semibold">TA permissions</span> — grading is limited to your assigned courses
            {taBannerCourses.map((c) => ` ${c.code}`).join(",")}. You can grade, leave feedback and publish marks for these sections only.
          </p>
        </div>
      )}

      {/* KPI strip — navy flagship band */}
      <div className="grid gap-3 rounded-xl border border-border/70 bg-card p-4 shadow-card sm:grid-cols-2 xl:grid-cols-4">
        {queueQ.isLoading ? (
          Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-[86px] animate-pulse rounded-lg bg-muted" />
          ))
        ) : (
          <>
            <KpiTile icon={ClipboardCheck} label="Ungraded" value={ungraded} hint="awaiting first marks" tone="text-amber-300" />
            <KpiTile icon={FileEdit} label="Graded" value={graded.length} hint="published to students" tone="text-sky-300" />
            <KpiTile icon={Hourglass} label="Late submissions" value={late} hint="penalty policy applied" tone="text-red-300" />
            <KpiTile icon={Timer} label="Avg turnaround" value={Math.round(turnaround * 10) / 10} hint="days from submit to grade" tone="text-brand" decimal />
          </>
        )}
      </div>

      <FadeIn className="grid gap-4 lg:grid-cols-5">
        <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card lg:col-span-2">
          {queueQ.isLoading ? (
            <div className="space-y-3">
              <Skeleton className="h-9 w-full" />
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-20 rounded-lg" />
              ))}
            </div>
          ) : (
            <GradingQueueList items={items} selectedId={effectiveSelectedId} onSelect={setSelectedId} />
          )}
        </div>
        <div className="lg:col-span-3">
          <GradingPanel key={effectiveSelectedId ?? "none"} item={selected} />
        </div>
      </FadeIn>
    </div>
  );
}

function KpiTile({
  icon: Icon, label, value, hint, tone, decimal,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: number | string;
  hint: string;
  tone: string;
  decimal?: boolean;
}) {
  return (
    <div className="rounded-lg border border-border/70 bg-muted/60 p-3.5">
      <div className="flex items-center justify-between">
        <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
        <Icon className={`h-4 w-4 ${tone}`} />
      </div>
      <p className="mt-1 text-2xl font-semibold text-foreground">
        {value}
        {decimal && <span className="ml-1 text-sm font-normal text-muted-foreground">days</span>}
      </p>
      <p className="text-[11px] text-muted-foreground">{hint}</p>
    </div>
  );
}

export default function GradingPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-4">
          <Skeleton className="h-8 w-56" />
          <Skeleton className="h-24 rounded-xl" />
        </div>
      }
    >
      <GradingWorkspace />
    </Suspense>
  );
}
