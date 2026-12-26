"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { Eye } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { DhKpis } from "@/components/features/department-head/dh-kpis";
import { WorkloadDistributionPanel } from "@/components/features/department-head/workload-distribution-panel";
import { CoursePerformancePanel } from "@/components/features/department-head/course-performance-panel";
import { WorkloadTrendsPanel } from "@/components/features/department-head/workload-trends-panel";
import { DeadlineHeatmapPanel } from "@/components/features/department-head/deadline-heatmap-panel";
import { HighRiskRegister } from "@/components/features/department-head/high-risk-register";
import { GradeDistributionPanel } from "@/components/features/department-head/grade-distribution-panel";
import { InstructorLoadPanel } from "@/components/features/department-head/instructor-load-panel";
import { ReportsPanel } from "@/components/features/department-head/reports-panel";
import { RolePredictions } from "@/components/features/ml/role-predictions";

export default function DepartmentHeadPage() {
  const semesterQ = useQuery({ queryKey: ["semester"], queryFn: async () => api.getSemester() });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Department of Computer Science — Workload Intelligence"
        subtitle="Enterprise analytics for teaching load, deadline pressure and student risk across the department"
        actions={
          semesterQ.data ? (
            <div className="flex items-center gap-2">
              <StatusBadge tone="brand">{semesterQ.data.current}</StatusBadge>
              <StatusBadge tone="neutral" dot={false}>
                {semesterQ.data.academicYear}
              </StatusBadge>
              <StatusBadge tone="info">
                <Eye className="h-3 w-3" /> Read-only analytics
              </StatusBadge>
            </div>
          ) : (
            <Skeleton className="h-5 w-64 rounded-full" />
          )
        }
      />
      <RolePredictions role="department_head" />

      <DhKpis />

      {/* Dense analytical grid — panels 1 & 4 are navy flagship panels */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <WorkloadDistributionPanel />
        <div className="lg:col-span-2">
          <CoursePerformancePanel />
        </div>

        <div className="lg:col-span-2">
          <WorkloadTrendsPanel />
        </div>
        <DeadlineHeatmapPanel />

        <div className="lg:col-span-2">
          <HighRiskRegister />
        </div>
        <GradeDistributionPanel />

        <div className="lg:col-span-2">
          <InstructorLoadPanel />
        </div>
        <ReportsPanel />
      </div>
    </div>
  );
}
