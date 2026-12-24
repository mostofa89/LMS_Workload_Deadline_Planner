"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { BookOpen, CalendarClock, ClipboardCheck, Send, Users } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import { StatCardSkeletons } from "@/components/common/states";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { instructorNameOf } from "./instructor-shared";

// ============================================================
// Instructor KPI row — 5 headline metrics
// ============================================================


export function InstructorKpis() {
  const router = useRouter();
  const { user } = useAuth();
  const instructorName = instructorNameOf(user);

  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });
  const assessmentsQ = useQuery({ queryKey: ["assessments"], queryFn: () => api.getAssessments() });
  const analyticsQ = useQuery({ queryKey: ["submission-analytics"], queryFn: () => api.getSubmissionAnalytics() });

  const loading = coursesQ.isLoading || queueQ.isLoading || assessmentsQ.isLoading || analyticsQ.isLoading;

  if (loading) {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCardSkeletons count={5} />
      </div>
    );
  }

  const taught = (coursesQ.data ?? []).filter((c) => c.instructor === instructorName);
  const totalStudents = taught.reduce((s, c) => s + c.enrolledStudents, 0);
  const ungraded = (queueQ.data ?? []).filter((g) => g.status === "ungraded").length;

  const startOfToday = new Date();
  startOfToday.setHours(0, 0, 0, 0);
  const in7Days = new Date(startOfToday);
  in7Days.setDate(in7Days.getDate() + 8); // inclusive window
  const upcoming7d = (assessmentsQ.data ?? []).filter((a) => {
    const due = new Date(a.dueAt);
    return due >= startOfToday && due <= in7Days;
  }).length;

  const assessments = assessmentsQ.data ?? [];
  const expected = assessments.reduce((s, a) => s + a.totalStudents, 0);
  const received = assessments.reduce((s, a) => s + a.submissionsCount, 0);
  const submissionRate = expected ? Math.round((received / expected) * 100) : 0;
  const trend = analyticsQ.data?.submissionTrend ?? [];
  const w8 = trend.at(-1)?.onTime;
  const w7 = trend.at(-2)?.onTime;
  const delta = w8 !== undefined && w7 !== undefined && w7 !== 0 ? Math.round(w8 - w7) : undefined;

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
      <StatCard
        label="Total Courses"
        value={taught.length}
        icon={BookOpen}
        iconClassName="bg-brand-soft text-brand"
        footer={<span className="text-[11px] text-muted-foreground">Active this semester</span>}
      />
      <StatCard
        label="Total Students"
        value={totalStudents}
        icon={Users}
        iconClassName="bg-info-soft text-info"
        footer={<span className="text-[11px] text-muted-foreground">Across {taught.length} taught courses</span>}
      />
      <StatCard
        label="Pending Grading"
        value={ungraded}
        icon={ClipboardCheck}
        iconClassName="bg-warning-soft text-warning"
        deltaLabel={ungraded > 0 ? "needs attention" : "all caught up"}
        onClick={() => router.push("/instructor/grading")}
      />
      <StatCard
        label="Upcoming Assessments"
        value={upcoming7d}
        icon={CalendarClock}
        iconClassName="bg-purple-soft text-purple"
        deltaLabel="next 7 days"
        onClick={() => router.push("/instructor?tab=assessments")}
      />
      <StatCard
        label="Submission Rate"
        value={`${submissionRate}%`}
        icon={Send}
        iconClassName="bg-success-soft text-success"
        delta={delta}
        deltaLabel="vs last week"
        footer={<span className="text-[11px] text-muted-foreground">{received} of {expected} expected submissions</span>}
      />
    </div>
  );
}
