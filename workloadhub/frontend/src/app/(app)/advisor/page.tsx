"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import type { StudentRisk } from "@/types";
import { ASSIGNED_STUDENTS, AdvisorKpis } from "@/components/features/advisor/advisor-kpis";
import { AtRiskTable } from "@/components/features/advisor/at-risk-table";
import { StudentDetailDialog } from "@/components/features/advisor/student-detail-dialog";
import { RiskDistributionPanel } from "@/components/features/advisor/risk-distribution-panel";
import { OverloadAlerts } from "@/components/features/advisor/overload-alerts";
import { ExtensionEscalations } from "@/components/features/advisor/extension-escalations";
import { InterventionsTimeline } from "@/components/features/advisor/interventions-timeline";
import { RepeatedMissedDeadlines } from "@/components/features/advisor/repeated-missed-deadlines";
import { RolePredictions } from "@/components/features/ml/role-predictions";

export default function AdvisorPage() {
  const { user } = useAuth();
  const semesterQ = useQuery({ queryKey: ["semester"], queryFn: async () => api.getSemester() });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);

  const openStudent = (student: StudentRisk) => {
    setSelectedId(student.id);
    setDialogOpen(true);
  };

  const name = user?.name ?? "Sofia Delgado";

  return (
    <div className="space-y-5">
      <PageHeader
        title={`Academic Advisor — ${name}`}
        subtitle="Student monitoring, workload overload alerts and intervention coordination"
        actions={
          semesterQ.data ? (
            <div className="flex items-center gap-2">
              <StatusBadge tone="brand">{ASSIGNED_STUDENTS} assigned students</StatusBadge>
              <StatusBadge tone="neutral" dot={false}>{semesterQ.data.current}</StatusBadge>
              <StatusBadge tone="purple" dot={false}>{semesterQ.data.academicYear}</StatusBadge>
            </div>
          ) : (
            <Skeleton className="h-5 w-72 rounded-full" />
          )
        }
      />
      <RolePredictions role="advisor" />

      <AdvisorKpis />

      {/* Main monitoring grid: table (2 cols) + monitoring rail */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <AtRiskTable onSelect={openStudent} />
        </div>

        <div className="space-y-6">
          <RiskDistributionPanel />
          <OverloadAlerts />
          <ExtensionEscalations />
          <InterventionsTimeline />
        </div>
      </div>

      <RepeatedMissedDeadlines />

      <StudentDetailDialog studentId={selectedId} open={dialogOpen} onOpenChange={setDialogOpen} />
    </div>
  );
}
