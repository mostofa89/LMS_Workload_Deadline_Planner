"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import Link from "next/link";
import { GraduationCap, ShieldCheck } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { ChartCard } from "@/components/charts/chart-card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAssignedCourses } from "@/components/features/instructor/instructor-shared";
import { TaKpis } from "@/components/features/ta/ta-kpis";
import { TaCourseCard } from "@/components/features/ta/ta-course-card";
import { TaGradingCompact } from "@/components/features/ta/ta-grading-compact";
import { TaLateTable } from "@/components/features/ta/ta-late-table";
import { TaStudentQuestions } from "@/components/features/ta/ta-student-questions";
import { TaMilestones } from "@/components/features/ta/ta-milestones";
import { TaModerationPanel } from "@/components/features/ta/ta-moderation-panel";
import { TaActivity } from "@/components/features/ta/ta-activity";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// TA workspace — assigned-course scoped dashboard with KPIs,
// grading shortcuts, moderation and engagement panels.
// ============================================================

export default function TeachingAssistantPage() {
  const { user, assignedIds, coursesQ } = useAssignedCourses();

  const assigned = (coursesQ.data ?? []).filter((c) => assignedIds.includes(c.id));

  return (
    <div className="space-y-5">
      <PageHeader
        title={`TA Workspace — ${user?.name ?? "Teaching Assistant"}`}
        subtitle={`Teaching Assistant · ${user?.department ?? "Computer Science"} · grading, feedback and discussion moderation`}
        actions={
          <Button asChild size="sm" className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90">
            <Link href="/assessments?tab=grading">
              <GraduationCap className="h-3.5 w-3.5" />
              Open gradebook
            </Link>
          </Button>
        }
      />

      {/* Per-role ML risk analysis — GradingTime + queue prioritiser */}
      <RolePredictions role="teaching_assistant" />

      {/* Assigned course chips */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-info/25 bg-info-soft px-2.5 py-1 text-[11px] font-medium text-info">
          <ShieldCheck className="h-3 w-3" />
          Assigned courses
        </span>
        {coursesQ.isLoading
          ? Array.from({ length: 1 }).map((_, i) => <Skeleton key={i} className="h-6 w-40 rounded-full" />)
          : assigned.map((c) => (
              <span
                key={c.id}
                className="inline-flex items-center gap-1.5 rounded-full border border-border/70 bg-card px-2.5 py-1 text-[11px] font-medium text-foreground shadow-card"
              >
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: c.color }} />
                {c.code} · {c.name}
              </span>
            ))}
        {assigned.length === 0 && !coursesQ.isLoading && (
          <span className="text-[11px] text-muted-foreground">No sections assigned — contact the course instructor.</span>
        )}
      </div>

      <TaKpis />

      <FadeIn className="grid gap-4 lg:grid-cols-3">
        <ChartCard title="My courses" description="Sections you support this semester">
          <TaCourseCard />
        </ChartCard>

        <ChartCard title="Grading queue" description="Assigned-section submissions awaiting review">
          <TaGradingCompact />
        </ChartCard>

        <ChartCard title="Student questions" description="Discussion threads from your sections">
          <TaStudentQuestions />
        </ChartCard>

        <ChartCard title="Late submissions" description="Deadline breaches with penalty summary">
          <TaLateTable />
        </ChartCard>

        <ChartCard title="Project milestones" description="Team milestones with submission progress">
          <TaMilestones />
        </ChartCard>

        <TaModerationPanel />

        <ChartCard
          className="lg:col-span-3"
          title="Recent activities"
          description="Your latest grading, replies and course support actions"
        >
          <TaActivity />
        </ChartCard>
      </FadeIn>
    </div>
  );
}
