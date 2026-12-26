"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { Suspense, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { CalendarClock, ClipboardList, GraduationCap, Megaphone, Plus } from "lucide-react";
import { PageHeader, SectionTitle } from "@/components/common/page-header";
import { ChartCard } from "@/components/charts/chart-card";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import type { Announcement } from "@/types";
import { greetingForHour, instructorNameOf } from "@/components/features/instructor/instructor-shared";
import { InstructorKpis } from "@/components/features/instructor/instructor-kpis";
import { CourseOverview } from "@/components/features/instructor/course-overview";
import { DeadlineTimeline } from "@/components/features/instructor/deadline-timeline";
import { SubmissionAnalytics } from "@/components/features/instructor/submission-analytics";
import { GradingQueueCard } from "@/components/features/instructor/grading-queue-card";
import { WorkloadDistribution } from "@/components/features/instructor/workload-distribution";
import { ClashWarnings } from "@/components/features/instructor/clash-warnings";
import { ExtensionRequestsCard } from "@/components/features/instructor/extension-requests-card";
import { AtRiskCard } from "@/components/features/instructor/at-risk-card";
import { InstructorActivity } from "@/components/features/instructor/instructor-activity";
import { AnnouncementsCard } from "@/components/features/instructor/announcements-card";
import { AnnouncementDialog } from "@/components/features/instructor/announcement-dialog";
import { AssessmentsTable } from "@/components/features/instructor/assessments-table";
import { CreateAssessmentDialog } from "@/components/features/instructor/create-assessment-dialog";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { DashboardSkeleton } from "@/components/common/dashboard-skeleton";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// Instructor dashboard — Overview (default) & Assessments tabs,
// tab state synced to the ?tab= query parameter.
// ============================================================


function InstructorDashboardInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user } = useAuth();
  const tab = searchParams.get("tab") === "assessments" ? "assessments" : "overview";

  const [createOpen, setCreateOpen] = useState(false);
  const [announceOpen, setAnnounceOpen] = useState(false);
  const [localAnnouncements, setLocalAnnouncements] = useState<Announcement[]>([]);

  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const instructorName = instructorNameOf(user);
  const taught = useMemo(
    () => (coursesQ.data ?? []).filter((c) => c.instructor === instructorName),
    [coursesQ.data, instructorName],
  );

  const hour = new Date().getHours();
  const greeting = greetingForHour(hour);
  const firstName = instructorName.replace(/^(Dr\.|Prof\.)\s*/, "").split(" ")[0];
  const department = user?.department ?? "";
  const semesterQ = useQuery({ queryKey: ["semester"], queryFn: api.getSemester });
  const semester = semesterQ.data ?? { current: "", academicYear: "", weeksElapsed: 0, weeksTotal: 0 };

  const setTab = (value: string) => {
    router.replace(value === "overview" ? "/instructor" : `/instructor?tab=${value}`, { scroll: false });
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title={`${greeting}, ${firstName}`}
        subtitle={`Instructor · ${department}  ·  ${semester.current} (${semester.academicYear}) — week ${semester.weeksElapsed} of ${semester.weeksTotal}`}
        actions={
          <>
            <Button variant="outline" size="sm" className="h-9 gap-1.5 bg-card text-xs" onClick={() => setAnnounceOpen(true)}>
              <Megaphone className="h-3.5 w-3.5" />
              Post announcement
            </Button>
            <Button size="sm" className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90" onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" />
              Create assessment
            </Button>
          </>
        }
      />

      {/* Per-role ML risk analysis — GradingTime + AtRiskRanker with statistical charts */}
      <RolePredictions role="instructor" />

      <Tabs value={tab} onValueChange={setTab} className="space-y-5">
        <TabsList className="h-9 bg-card p-1 shadow-card">
          <TabsTrigger value="overview" className="gap-1.5 px-3 text-xs">
            <GraduationCap className="h-3.5 w-3.5" />
            Overview
          </TabsTrigger>
          <TabsTrigger value="assessments" className="gap-1.5 px-3 text-xs">
            <ClipboardList className="h-3.5 w-3.5" />
            Assessments
          </TabsTrigger>
        </TabsList>

        {/* ---------------- Overview ---------------- */}
        <TabsContent value="overview" className="mt-0 space-y-5">
          <InstructorKpis />

          <FadeIn className="grid gap-4 lg:grid-cols-3">
            <ChartCard
              className="lg:col-span-2"
              title="Course overview"
              description="Enrollment, cohort progress and grading load for your taught courses"
            >
              <CourseOverview />
            </ChartCard>

            <ChartCard
              title="Upcoming deadlines"
              description="Next assessments by due date with live submission rates"
              actions={
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button variant="ghost" size="icon" className="h-7 w-7" onClick={() => setTab("assessments")} aria-label="Open assessments tab">
                      <CalendarClock className="h-3.5 w-3.5" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>View all assessments</TooltipContent>
                </Tooltip>
              }
            >
              <DeadlineTimeline />
            </ChartCard>

            <SubmissionAnalytics />

            <ChartCard
              title="Pending grading queue"
              description="Oldest submissions first — grade without leaving the dashboard"
            >
              <GradingQueueCard />
            </ChartCard>

            <ChartCard
              className="lg:col-span-2"
              title="Course workload distribution"
              description="Estimated vs actual student effort per week (cohort hours)"
            >
              <WorkloadDistribution />
            </ChartCard>

            <ChartCard
              title="Deadline clash warnings"
              description="Conflicts affecting your courses this cycle"
            >
              <ClashWarnings />
            </ChartCard>

            <ChartCard
              title="Extension requests"
              description="Quick approve / reject for pending student requests"
            >
              <ExtensionRequestsCard />
            </ChartCard>

            <ChartCard
              title="At-risk students"
              description="Highest risk scores across the cohort"
            >
              <AtRiskCard />
            </ChartCard>

            <ChartCard
              title="Recent course activities"
              description="Your latest grading, posting and scheduling actions"
            >
              <InstructorActivity />
            </ChartCard>

            <ChartCard
              className="lg:col-span-3"
              title="Announcements management"
              description="Publish and review course-wide updates"
            >
              <AnnouncementsCard
                courses={taught}
                localAdded={localAnnouncements}
                onNew={() => setAnnounceOpen(true)}
              />
            </ChartCard>
          </FadeIn>
        </TabsContent>

        {/* ---------------- Assessments ---------------- */}
        <TabsContent value="assessments" className="mt-0 space-y-4">
          <SectionTitle
            title="All assessments"
            description="Assignments, quizzes, exams and project milestones across your courses"
            actions={
              <Button size="sm" variant="outline" className="h-8 gap-1.5 bg-card text-xs" onClick={() => setCreateOpen(true)}>
                <Plus className="h-3.5 w-3.5" />
                New
              </Button>
            }
          />
          <AssessmentsTable onCreateClick={() => setCreateOpen(true)} />
        </TabsContent>
      </Tabs>

      <CreateAssessmentDialog open={createOpen} onOpenChange={setCreateOpen} courses={taught} />
      <AnnouncementDialog
        open={announceOpen}
        onOpenChange={setAnnounceOpen}
        courses={taught}
        onPosted={(a) => setLocalAnnouncements((prev) => [a, ...prev])}
      />
    </div>
  );
}

export default function InstructorPage() {
  return (
    <Suspense
      fallback={<DashboardSkeleton titleWidth="w-64" subtitleWidth="w-80" />}
    >
      <InstructorDashboardInner />
    </Suspense>
  );
}
