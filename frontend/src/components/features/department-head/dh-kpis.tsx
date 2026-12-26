"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Activity, BookOpen, CheckCircle2, ShieldAlert, Users } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import { StatCardSkeletons } from "@/components/common/states";
import { api } from "@/lib/api";
import type { DepartmentPerformanceRow } from "@/lib/api-remote";
import { departmentWorkloadScore } from "./dh-utils";
import type { Course } from "@/types";
import { FadeIn } from "@/components/common/fade-in";


export function DhKpis() {
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const perfQ = useQuery({ queryKey: ["dept-course-performance"], queryFn: () => api.getDepartmentCoursePerformance() });

  if (coursesQ.isLoading || perfQ.isLoading) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCardSkeletons count={5} />
      </div>
    );
  }

  const courses = (coursesQ.data ?? []) as Course[];
  const perf = perfQ.data ?? [];
  const students = courses.reduce((s, c) => s + c.enrolledStudents, 0);
  const atRisk = perf.reduce((s, p) => s + p.atRisk, 0);
  const completionRate = perf.length ? Math.round(perf.reduce((s, p) => s + p.completion, 0) / perf.length) : 0;
  const score = departmentWorkloadScore(courses);

  return (
    <FadeIn className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
      <StatCard
        label="Total courses"
        value={courses.length}
        icon={BookOpen}
        iconClassName="bg-brand-soft text-brand"
        footer={<span className="text-[11px] text-muted-foreground">{courses.filter((c) => c.department === "Computer Science").length} CS · cross-listed others</span>}
      />
      <StatCard
        label="Total students"
        value={students}
        icon={Users}
        iconClassName="bg-info-soft text-info"
      />
      {/* Navy analytical tile — department workload score */}
      <div className="relative overflow-hidden rounded-xl border border-border/70 bg-card p-4 shadow-card">
        <div className="flex items-start justify-between gap-2">
          <div>
            <p className="truncate text-xs font-medium text-muted-foreground">Department workload score</p>
            <p className="mt-1 text-2xl font-semibold tracking-tight text-foreground">
              {score}<span className="text-sm font-normal text-muted-foreground">/100</span>
            </p>
          </div>
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-muted text-foreground">
            <Activity size={18} className="h-4.5 w-4.5" />
          </div>
        </div>
        <div className="mt-2 flex items-center gap-2">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <motion.div
              initial={{ width: 0 }}
              animate={{ width: `${score}%` }}
              transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1] }}
              className="h-full rounded-full bg-emerald-400"
            />
          </div>
          <span className="whitespace-nowrap text-[10px] text-muted-foreground">healthy ≥ 75</span>
        </div>
      </div>
      <StatCard
        label="At-risk students"
        value={atRisk}
        icon={ShieldAlert}
        iconClassName="bg-danger-soft text-danger"
        footer={<span className="text-[11px] text-muted-foreground">{Math.round((atRisk / (students || 1)) * 100)}% of enrolled cohort</span>}
      />
      <StatCard
        label="Assessment completion rate"
        value={`${completionRate}%`}
        icon={CheckCircle2}
        iconClassName="bg-success-soft text-success"
      />
    </FadeIn>
  );
}
