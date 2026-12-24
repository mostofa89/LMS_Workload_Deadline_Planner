"use client";

// Feature F23 / FR-23 — Report Export (Owner: Member 4)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import { CalendarClock, FileBarChart, FileSpreadsheet, FileText, ShieldAlert, TrendingUp } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ChartCard } from "@/components/charts/chart-card";
import { api, errorMessage } from "@/lib/api";
import { defaultDateRange } from "@/components/features/reports/report-data";

const REPORTS = [
  {
    id: "workload",
    title: "Workload Report",
    description: "Instructor hours, capacity and load balance across the term",
    kind: "department_workload",
    icon: FileBarChart,
    tile: "bg-brand-soft text-brand",
  },
  {
    id: "deadline",
    title: "Deadline Report",
    description: "Weekly deadline density, clashes and swap decisions",
    kind: "deadlines",
    icon: CalendarClock,
    tile: "bg-purple-soft text-purple",
  },
  {
    id: "atrisk",
    title: "At-Risk Report",
    description: "Flagged students per course with intervention coverage",
    kind: "risk_list",
    icon: ShieldAlert,
    tile: "bg-danger-soft text-danger",
  },
  {
    id: "performance",
    title: "Performance Report",
    description: "Course scores, completion rates and grade distribution",
    kind: "workload",
    icon: TrendingUp,
    tile: "bg-success-soft text-success",
  },
] as const;

/** Panel 8 — Department reports with export actions (analytics-only role; exports are read-only). */
export function ReportsPanel() {
  const semesterQ = useQuery({ queryKey: ["semester"], queryFn: async () => api.getSemester() });
  const [from, to] = defaultDateRange();
  const exportM = useMutation({
    mutationFn: ({ kind, format }: { kind: (typeof REPORTS)[number]["kind"]; format: "pdf" | "xlsx" }) =>
      api.requestReport({ kind, file_format: format, date_from: from, date_to: to }),
    onSuccess: (_, variables) => {
      toast.success("Report requested", {
        description: `${variables.format === "pdf" ? "PDF" : "Excel"} export is being prepared in the report center.`,
      });
    },
    onError: (error) => {
      toast.error("Couldn't create the report", { description: errorMessage(error) });
    },
  });

  return (
    <ChartCard
      title="Department reports"
      description={semesterQ.data ? `Ready-to-export snapshots · ${semesterQ.data.current}` : "Ready-to-export snapshots"}
      actions={
        <Link href="/reports" className="text-[11px] font-medium text-brand underline-offset-2 hover:underline">
          View all
        </Link>
      }
      contentClassName="grid min-w-0 grid-cols-1 gap-3"
    >
      {REPORTS.map((report) => (
        <div key={report.id} className="flex min-w-0 flex-col rounded-lg border border-border/60 bg-card p-3 transition-shadow hover:shadow-card">
          <div className="flex items-start gap-2.5">
            <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${report.tile}`}>
              <report.icon className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-[13px] font-semibold text-foreground">{report.title}</p>
              <p className="mt-0.5 line-clamp-2 text-[10px] leading-relaxed text-muted-foreground">{report.description}</p>
            </div>
          </div>
          <div className="mt-3 flex items-center gap-1.5">
            <Button
              size="sm"
              variant="outline"
              className="h-7 min-w-0 flex-1 gap-1 bg-card px-1 text-[10px] whitespace-nowrap"
              onClick={() => exportM.mutate({ kind: report.kind, format: "pdf" })}
              disabled={exportM.isPending}
            >
              <FileText className="h-3 w-3" /> {exportM.isPending ? "Preparing…" : "Export PDF"}
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="h-7 min-w-0 flex-1 gap-1 bg-card px-1 text-[10px] whitespace-nowrap"
              onClick={() => exportM.mutate({ kind: report.kind, format: "xlsx" })}
              disabled={exportM.isPending}
            >
              <FileSpreadsheet className="h-3 w-3" /> {exportM.isPending ? "Preparing…" : "Export Excel"}
            </Button>
          </div>
        </div>
      ))}
    </ChartCard>
  );
}
