"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/components/common/page-header";
import { ChartCard } from "@/components/charts/chart-card";
import { StatCardSkeletons } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage } from "@/lib/api";
import { StudentIdentityCard } from "@/components/features/parent/student-identity-card";
import { ParentKpis } from "@/components/features/parent/parent-kpis";
import { AcademicProgressPanel } from "@/components/features/parent/academic-progress";
import { UpcomingDeadlinesList } from "@/components/features/parent/upcoming-deadlines";
import { ParentAnnouncements } from "@/components/features/parent/parent-announcements";
import { NotificationPreferences } from "@/components/features/parent/notification-preferences";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// 18. Family Portal — /parent (Parent / Guardian)
// Simplified, read-only view of one linked student.
// Privacy: no other students' data, no private discussions,
// no extension documents, no detailed time logs.
// ============================================================

export default function ParentPage() {
  const summaryQ = useQuery({ queryKey: ["parent-summary"], queryFn: () => api.getParentSummary() });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Family Portal"
        subtitle="A calm, read-only summary of your linked student's progress this term"
      />
      <RolePredictions role="parent" />

      {summaryQ.isError && (
        <div role="alert" className="rounded-xl border border-border/70 bg-card p-5 text-sm text-muted-foreground">
          {errorMessage(summaryQ.error, "Couldn't load the student summary.")}
        </div>
      )}
      {summaryQ.isLoading ? (
        <Skeleton className="h-[88px] w-full rounded-xl" />
      ) : summaryQ.data ? (
        <>
          <StudentIdentityCard student={summaryQ.data.student} />
          <p className="rounded-lg bg-muted/50 px-3 py-2 text-[11px] text-muted-foreground">
            {summaryQ.data.privacyNote} Shared with you: {summaryQ.data.permittedFields.map((f) => f.replace(/_/g, " ")).join(", ") || "nothing yet"}.
          </p>
        </>
      ) : null}

      {summaryQ.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCardSkeletons count={4} />
        </div>
      ) : summaryQ.data ? (
        <ParentKpis summary={summaryQ.data} />
      ) : null}

      <FadeIn className="grid gap-4 lg:grid-cols-3">
        {/* 1 — Academic progress report (navy flagship panel) */}
        {summaryQ.isLoading || !summaryQ.data ? (
          <Skeleton className="h-96 rounded-xl lg:col-span-2" />
        ) : (
          <AcademicProgressPanel summary={summaryQ.data} />
        )}

        {/* 2 — Upcoming deadlines (read-only) */}
        <ChartCard
          title="Upcoming deadlines"
          description="What's due next and whether it has been submitted"
        >
          {summaryQ.isLoading || !summaryQ.data ? (
            <div className="space-y-3">
              {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-20 w-full" />)}
            </div>
          ) : (
            <UpcomingDeadlinesList deadlines={summaryQ.data.upcomingDeadlines} />
          )}
        </ChartCard>


        {/* 4 — Important announcements (served by /parent/summary) */}
        <ChartCard
          title="Important announcements"
          description="Pinned and urgent notices from courses and the university"
        >
          {summaryQ.isLoading || !summaryQ.data ? (
            <div className="space-y-3">
              {Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-16 w-full" />)}
            </div>
          ) : (
            <ParentAnnouncements announcements={summaryQ.data.announcements} />
          )}
        </ChartCard>


        {/* 6 — Notification preferences */}
        <ChartCard
          title="Notification preferences"
          description="Choose which updates reach you and how"
        >
          <NotificationPreferences />
        </ChartCard>
      </FadeIn>
    </div>
  );
}
