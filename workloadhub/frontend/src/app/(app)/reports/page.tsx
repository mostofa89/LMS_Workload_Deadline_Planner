"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import { LayoutDashboard, Lock } from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/contexts/auth-context";
import { roleDefinition } from "@/lib/constants";
import { useCapabilities } from "@/hooks/use-capabilities";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "@/lib/api";
import { ServerExports } from "@/components/features/reports/server-exports";
import { ReportForm } from "@/components/features/reports/report-form";
import { ReportTypeRail } from "@/components/features/reports/report-type-rail";
import { defaultDateRange, reportsForRole, type ReportFilters, type ReportTypeId } from "@/components/features/reports/report-data";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// Feature F23 / FR-23 — Report Export (Owner: Member 4). /reports: report generation + export.
// Gated behind the `report_export` permission (report.export for staff, report.export_student for
// Academic Advisors and Parents/Guardians, who export one student's progress report).
// Students, support and TAs see an elevated-permissions notice instead.
// ============================================================

export default function ReportsPage() {
  const { user } = useAuth();
  const role = user?.role ?? "student";
  const { can } = useCapabilities();
  const qc = useQueryClient();
  const canExport = can("report_export");

  const visible = useMemo(() => (canExport ? reportsForRole(role) : []), [canExport, role]);
  const disabledTypes = useMemo(
    () => new Set(reportsForRole("admin").filter((t) => !visible.some((v) => v.typeId === t.typeId)).map((t) => t.typeId)),
    [visible],
  );

  const [range] = useState(defaultDateRange);
  const [selectedTypeRaw, setSelectedType] = useState<ReportTypeId>(visible[0]?.typeId ?? "late_submission");
  // Keep the selection valid if the demo role switcher changes permissions mid-session
  const selectedType: ReportTypeId = visible.some((v) => v.typeId === selectedTypeRaw)
    ? selectedTypeRaw
    : visible[0]?.typeId ?? "late_submission";
  const [filters, setFilters] = useState<ReportFilters>({
    from: range[0],
    to: range[1],
    course: "all",
    department: "all",
    student: "all",
    format: "pdf",
  });
  const [phase, setPhase] = useState<"idle" | "generating" | "ready">("idle");
  const KIND: Record<ReportTypeId, string> = {
    student_workload: "workload", course_deadline: "deadlines", extension_history: "extension_history",
    late_submission: "late_submissions", at_risk: "risk_list", department_workload: "department_workload",
    student_progress: "student_progress",
  };
  const requestM = useMutation({
    mutationFn: () => api.requestReport({
      kind: KIND[selectedType], file_format: filters.format === "excel" ? "xlsx" : "pdf",
      date_from: filters.from, date_to: filters.to,
      section_id: selectedType !== "student_progress" && filters.course !== "all" ? filters.course : undefined,
      student_id: selectedType === "student_progress" && filters.student !== "all" ? filters.student : undefined,
    }),
    onSuccess: () => {
      setPhase("ready");
      toast.success("Report requested", { description: "It appears under “Your exports” when it's ready." });
      void qc.invalidateQueries({ queryKey: ["report-exports"] });
    },
    onError: (e) => {
      setPhase("idle");
      toast.error("Couldn't create the report", { description: errorMessage(e) });
    },
  });

  if (!canExport) {
    return (
      <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }} className="space-y-4">
        <PageHeader title="Reports" subtitle="Generate and export institutional reports" />
        <EmptyState
          icon={Lock}
          title="Report export requires elevated permissions"
          description={`Your current role (${user?.roleName ?? "unknown"}) does not include the report_export permission. Contact your administrator or program coordinator if you believe this is an error.`}
          action={
            <Button asChild className="bg-brand text-white hover:bg-brand/90">
              <Link href={user ? roleDefinition(user.role).homeRoute : "/login"}>
                <LayoutDashboard className="h-4 w-4" /> Back to dashboard
              </Link>
            </Button>
          }
        />
      </motion.div>
    );
  }

  const patchFilters = (patch: Partial<ReportFilters>) => {
    setFilters((f) => ({ ...f, ...patch }));
    setPhase("idle"); // stale preview once filters change
  };

  const generate = () => {
    if (filters.to < filters.from) {
      toast.error("Invalid date range", { description: "The 'To' date must be after the 'From' date." });
      return;
    }
    if (selectedType === "student_progress" && filters.student === "all") {
      toast.error("Choose a student", { description: "A progress report covers one student." });
      return;
    }
    setPhase("generating");
    requestM.mutate();
  };

  return (
    <FadeIn className="space-y-4">
      <PageHeader
        title="Reports"
        subtitle="Generate and export institutional reports"
        actions={
          <span className="inline-flex items-center gap-1.5 rounded-full bg-info-soft px-3 py-1.5 text-xs font-medium text-info">
            <Lock className="h-3 w-3" /> {user?.roleName} access
          </span>
        }
      />

      <div className="grid gap-4 lg:grid-cols-[300px_1fr] xl:grid-cols-[340px_1fr]">
        {/* Left rail */}
        <div className="space-y-4">
          <ReportTypeRail
            selected={selectedType}
            onSelect={(id) => {
              setSelectedType(id);
              setPhase("idle");
            }}
            disabledTypes={disabledTypes}
          />
          <div className="hidden lg:block">
            <ServerExports />
          </div>
        </div>

        {/* Main column */}
        <div className="space-y-4">
          <Card className="rounded-xl border border-border/70 p-5 shadow-card">
            <h2 className="text-sm font-semibold text-foreground">Report configuration</h2>
            <p className="mt-0.5 text-xs text-muted-foreground">
              Choose the period, narrow the scope and preview the rows before exporting.
            </p>
            <div className="mt-4">
              <ReportForm
                typeId={selectedType}
                filters={filters}
                onChange={patchFilters}
                onGenerate={generate}
                generating={phase === "generating"}
              />
            </div>
          </Card>


          <div className="lg:hidden">
            <ServerExports />
          </div>
        </div>
      </div>
    </FadeIn>
  );
}
