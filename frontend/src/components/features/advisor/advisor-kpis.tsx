"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { AlertOctagon, CalendarX2, ClipboardCheck, FileClock, Gauge, Users } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import { StatCardSkeletons } from "@/components/common/states";
import { api } from "@/lib/api";
import type { StudentRisk } from "@/types";
import { FadeIn } from "@/components/common/fade-in";

export const ASSIGNED_STUDENTS = 126;

/** Shared derived metrics from the at-risk cohort (used by KPIs and page sections). */
export function advisorMetrics(students: StudentRisk[]) {
  return {
    atRisk: students.filter((s) => s.riskLevel === "medium" || s.riskLevel === "high" || s.riskLevel === "critical").length,
    repeatedMissed: students.filter((s) => s.missedDeadlines >= 3).length,
    overloaded: students.filter((s) => s.workloadStatus === "overloaded").length,
    activeInterventions: students.filter((s) => s.interventionStatus && s.interventionStatus !== "none").length,
  };
}

export function AdvisorKpis() {
  const studentsQ = useQuery({ queryKey: ["students-at-risk"], queryFn: () => api.getStudentsAtRisk() });
  // Scoped to the advisor caseload (/advisees/extensions, advisees.access).
  // The raw /extensions feed 403s for advisors by design — extensions.access
  // belongs to students/instructor/coordinator roles.
  const extensionsQ = useQuery({ queryKey: ["advisee-extensions"], queryFn: () => api.getAdviseeExtensions() });

  if (studentsQ.isLoading || extensionsQ.isLoading) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6">
        <StatCardSkeletons count={6} />
      </div>
    );
  }

  const metrics = advisorMetrics(studentsQ.data ?? []);
  const escalations = (extensionsQ.data ?? []).filter((e) => e.status === "pending").length;

  return (
    <FadeIn className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6">
      <StatCard
        label="Assigned students"
        value={ASSIGNED_STUDENTS}
        icon={Users}
        iconClassName="bg-brand-soft text-brand"
        footer={<span className="text-[11px] text-muted-foreground">Active advisees</span>}
      />
      <StatCard
        label="At-risk students"
        value={metrics.atRisk}
        icon={AlertOctagon}
        iconClassName="bg-danger-soft text-danger"
        footer={<span className="text-[11px] text-muted-foreground">Medium, high or critical risk level</span>}
      />
      <StatCard
        label="Repeated missed deadlines"
        value={metrics.repeatedMissed}
        icon={CalendarX2}
        iconClassName="bg-warning-soft text-warning"
        footer={<span className="text-[11px] text-muted-foreground">3+ missed deadlines (policy TH-4)</span>}
      />
      <StatCard
        label="Workload overload alerts"
        value={metrics.overloaded}
        icon={Gauge}
        iconClassName="bg-info-soft text-info"
        footer={<span className="text-[11px] text-muted-foreground">Students above weekly capacity</span>}
      />
      <StatCard
        label="Extension escalations"
        value={escalations}
        icon={FileClock}
        iconClassName="bg-purple-soft text-purple"
        footer={<span className="text-[11px] text-muted-foreground">Pending requests awaiting review</span>}
      />
      <StatCard
        label="Active interventions"
        value={metrics.activeInterventions}
        icon={ClipboardCheck}
        iconClassName="bg-success-soft text-success"
        footer={<span className="text-[11px] text-muted-foreground">Monitoring, contact or meeting in progress</span>}
      />
    </FadeIn>
  );
}
