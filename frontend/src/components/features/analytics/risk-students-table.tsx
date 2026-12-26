"use client";

// Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)

import { useMemo } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { UserX } from "lucide-react";
import { DataTable } from "@/components/tables/data-table";
import { StatusBadge } from "@/components/common/badges";
import { EmptyState } from "@/components/common/states";
import { cn } from "@/lib/utils";

// ============================================================
// W2-C — High-risk students table (risk level high + critical)
// with an inline risk-score meter per row.
// ============================================================

export interface RiskStudentRow {
  id: string;
  name: string;
  studentId: string;
  department: string;
  riskScore: number;
  riskSource?: "ml" | "rules";
  reasons?: string[];
  riskLevel: "low" | "medium" | "high" | "critical";
  missedDeadlines: number;
  lateSubmissions: number;
}

/** Shows whether a score came from the ML model or the rules, with the reasons on hover/focus. */
export function RiskSourceTag({ source, reasons }: { source?: "ml" | "rules"; reasons?: string[] }) {
  if (!source) return null;
  const label = source === "ml" ? "Model" : "Rules";
  const title = `${source === "ml" ? "Scored by the activated ML model" : "Scored by the documented rules"}${reasons?.length ? ` — ${reasons.join("; ")}` : ""}`;
  return (
    <span title={title} aria-label={title} tabIndex={0} className="rounded bg-muted px-1 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-muted-foreground">
      {label}
    </span>
  );
}

function scoreColor(score: number): string {
  if (score >= 80) return "bg-danger";
  if (score >= 60) return "bg-warning";
  return "bg-info";
}

const columns: ColumnDef<RiskStudentRow, unknown>[] = [
  {
    accessorKey: "name",
    header: "Student",
    cell: ({ row }) => (
      <div className="min-w-0">
        <p className="truncate text-xs font-semibold text-foreground">{row.original.name}</p>
        <p className="text-[11px] text-muted-foreground">{row.original.studentId}</p>
      </div>
    ),
  },
  {
    accessorKey: "department",
    header: "Department",
    cell: ({ row }) => <span className="text-xs text-muted-foreground">{row.original.department}</span>,
  },
  {
    accessorKey: "riskScore",
    header: "Risk score",
    cell: ({ row }) => (
      <div className="flex min-w-[120px] items-center gap-2">
        <div className="h-1.5 w-full max-w-[90px] overflow-hidden rounded-full bg-muted">
          <div
            className={cn("h-full rounded-full", scoreColor(row.original.riskScore))}
            style={{ width: `${row.original.riskScore}%` }}
          />
        </div>
        <span className="text-xs font-semibold tabular-nums text-foreground">{row.original.riskScore}</span>
        <RiskSourceTag source={row.original.riskSource} reasons={row.original.reasons} />
      </div>
    ),
  },
  {
    accessorKey: "missedDeadlines",
    header: "Missed",
    cell: ({ row }) => <span className="text-xs tabular-nums text-foreground">{row.original.missedDeadlines}</span>,
  },
  {
    accessorKey: "lateSubmissions",
    header: "Late subs",
    cell: ({ row }) => <span className="text-xs tabular-nums text-foreground">{row.original.lateSubmissions}</span>,
  },
  {
    accessorKey: "riskLevel",
    header: "Level",
    cell: ({ row }) =>
      row.original.riskLevel === "critical" ? (
        <StatusBadge tone="danger">Critical</StatusBadge>
      ) : (
        <StatusBadge tone="warning">High</StatusBadge>
      ),
  },
];

export function RiskStudentsTable({ students }: { students: RiskStudentRow[] }) {
  const highRisk = useMemo(
    () =>
      students
        .filter((s) => s.riskLevel === "high" || s.riskLevel === "critical")
        .sort((a, b) => b.riskScore - a.riskScore),
    [students],
  );

  if (!highRisk.length) {
    return (
      <EmptyState
        icon={UserX}
        title="No high-risk students"
        description="Nobody is currently above the intervention threshold in this scope."
      />
    );
  }

  return <DataTable noun="students" columns={columns} data={highRisk} emptyMessage="No high-risk students in this scope." />;
}
