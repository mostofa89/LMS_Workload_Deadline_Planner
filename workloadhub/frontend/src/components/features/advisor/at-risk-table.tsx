"use client";

// Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Lock } from "lucide-react";
import type { ColumnDef } from "@tanstack/react-table";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge, WorkloadBadge } from "@/components/common/badges";
import { DataTable } from "@/components/tables/data-table";
import { SectionTitle } from "@/components/common/page-header";
import { TableSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import type { StudentRisk } from "@/types";
import { initialsOf } from "@/components/features/instructor/instructor-shared";
import { INTERVENTION_LABEL, INTERVENTION_TONE, RISK_BAR_COLOR, RISK_TONE } from "./advisor-utils";
import { RiskSourceTag } from "@/components/features/analytics/risk-students-table";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";

type RiskFilter = "all" | "low" | "medium" | "high" | "critical";

interface Props {
  onSelect: (student: StudentRisk) => void;
}

export function AtRiskTable({ onSelect }: Props) {
  const [search, setSearch] = useState("");
  const [riskFilter, setRiskFilter] = useState<RiskFilter>("all");

  const studentsQ = useQuery({ queryKey: ["students-at-risk"], queryFn: () => api.getStudentsAtRisk() });

  const filtered = useMemo(() => {
    const students = studentsQ.data ?? [];
    return students.filter((s) => {
      const matchesRisk = riskFilter === "all" || s.riskLevel === riskFilter;
      return matchesRisk && matchesSearch(search, s.name, s.studentId, s.department);
    });
  }, [studentsQ.data, search, riskFilter]);

  const columns = useMemo<ColumnDef<StudentRisk, unknown>[]>(
    () => [
      {
        accessorKey: "name",
        header: "Student",
        cell: ({ row }) => (
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-soft text-[10px] font-semibold text-brand">
              {initialsOf(row.original.name)}
            </span>
            <div className="min-w-0">
              <p className="truncate text-[13px] font-medium text-foreground">{row.original.name}</p>
              <p className="text-[10px] text-muted-foreground">{row.original.studentId}</p>
            </div>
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
          <div className="flex w-24 items-center gap-2">
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
              <div className="h-full rounded-full" style={{ width: `${row.original.riskScore}%`, background: RISK_BAR_COLOR[row.original.riskLevel] }} />
            </div>
            <span className="text-[11px] font-semibold text-foreground">{row.original.riskScore}</span>
            <RiskSourceTag source={row.original.riskSource} reasons={row.original.reasons} />
          </div>
        ),
      },
      {
        accessorKey: "riskLevel",
        header: "Risk level",
        cell: ({ row }) => <StatusBadge tone={RISK_TONE[row.original.riskLevel]}>{row.original.riskLevel}</StatusBadge>,
      },
      {
        accessorKey: "missedDeadlines",
        header: "Missed",
        cell: ({ row }) => (
          <span className={row.original.missedDeadlines >= 3 ? "font-semibold text-danger" : "text-muted-foreground"}>
            {row.original.missedDeadlines}
          </span>
        ),
      },
      {
        accessorKey: "lateSubmissions",
        header: "Late subs",
        cell: ({ row }) => <span className="text-muted-foreground">{row.original.lateSubmissions}</span>,
      },
      {
        id: "trend",
        accessorFn: (r) => r.gpaTrend[r.gpaTrend.length - 1] - r.gpaTrend[0],
        header: "Trend",
        cell: ({ row }) => {
          const delta = row.original.gpaTrend[row.original.gpaTrend.length - 1] - row.original.gpaTrend[0];
          const up = delta >= 0;
          return (
            <span className={`inline-flex items-center gap-1 text-[11px] font-medium ${up ? "text-success" : "text-danger"}`}>
              {up ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />}
              {up ? "+" : ""}{delta.toFixed(1)}
            </span>
          );
        },
      },
      {
        id: "workload",
        accessorFn: (r) => r.workloadStatus,
        header: "Workload",
        cell: ({ row }) => <WorkloadBadge status={row.original.workloadStatus} />,
      },
      {
        id: "intervention",
        accessorFn: (r) => r.interventionStatus ?? "none",
        header: "Status",
        cell: ({ row }) => {
          const status = row.original.interventionStatus ?? "none";
          return (
            <StatusBadge tone={INTERVENTION_TONE[status]} dot={status !== "none"}>
              {INTERVENTION_LABEL[status]}
            </StatusBadge>
          );
        },
      },
    ],
    [],
  );

  return (
    <section>
      <SectionTitle
        title="At-risk student management"
        description="Students flagged by the workload & deadline risk model — click a row for the full profile and interventions"
        actions={
          <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">
            <Lock className="h-3 w-3" /> Data shown per FERPA-visible fields
          </span>
        }
      />

      {/* Filters */}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <SearchInput value={search} onChange={setSearch} placeholder="Search name, ID or department…" label="Search at-risk students" size="sm" className="w-full max-w-xs" />
        <Select value={riskFilter} onValueChange={(v) => setRiskFilter(v as RiskFilter)}>
          <SelectTrigger className="h-8 w-[150px] bg-card text-xs" aria-label="Filter by risk level">
            <SelectValue placeholder="Risk level" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">All risk levels</SelectItem>
            <SelectItem value="critical" className="text-xs">Critical</SelectItem>
            <SelectItem value="high" className="text-xs">High</SelectItem>
            <SelectItem value="medium" className="text-xs">Medium</SelectItem>
            <SelectItem value="low" className="text-xs">Low</SelectItem>
          </SelectContent>
        </Select>
        <span className="text-[11px] text-muted-foreground">
          {filtered.length} of {(studentsQ.data ?? []).length} students
        </span>
      </div>

      {studentsQ.isLoading ? (
        <TableSkeleton rows={6} />
      ) : (
        <DataTable noun="students" data={filtered} columns={columns} onRowClick={onSelect} emptyMessage="No students match the current filters." />
      )}
    </section>
  );
}
