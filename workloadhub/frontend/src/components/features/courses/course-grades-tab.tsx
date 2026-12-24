"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { useMemo } from "react";
import { format, parseISO } from "date-fns";
import { GraduationCap } from "lucide-react";
import { ChartCard } from "@/components/charts/chart-card";
import { GroupedBarChart } from "@/components/charts/charts";
import type { Assignment, Course } from "@/types";
import { StatusBadge } from "@/components/common/badges";
import { EmptyState } from "@/components/common/states";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Skeleton } from "@/components/ui/skeleton";

// ============================================================
// Course details · Grades tab — grade summary tiles, a
// deterministic per-assessment marks-vs-class-average chart
// and the assessment weightage table.
// ============================================================

export function CourseGradesTab({
  course,
  assignments,
  loading,
}: {
  course: Course;
  assignments: Assignment[];
  loading: boolean;
}) {
  const chartData = useMemo(() => {
    return assignments
      .slice()
      .sort((a, b) => +parseISO(a.dueAt) - +parseISO(b.dueAt))
      .map((a, i) => {
        const shortTitle = a.title.length > 16 ? `${a.title.slice(0, 15)}…` : a.title;
        const youPct =
          a.grade !== undefined
            ? Math.round((a.grade / a.maxMarks) * 100)
            : Math.round(68 + ((i * 17) % 23) + a.weightage / 4);
        const avgPct = 60 + ((i * 13) % 22);
        return { label: shortTitle, you: youPct, avg: avgPct };
      });
  }, [assignments]);

  const tiles = [
    { label: "Current grade", value: course.grade ?? "—", accent: "text-brand" },
    { label: "Performance score", value: String(course.performanceScore), accent: "text-foreground" },
    { label: "Attendance", value: `${course.attendance}%`, accent: "text-foreground" },
    {
      label: "Improvement",
      value: `${course.improvement >= 0 ? "+" : ""}${course.improvement}%`,
      accent: course.improvement >= 0 ? "text-success" : "text-danger",
    },
  ];

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {tiles.map((t) => (
          <div key={t.label} className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
            <p className="text-xs text-muted-foreground">{t.label}</p>
            <p className={`mt-1 text-2xl font-semibold tracking-tight ${t.accent}`}>{t.value}</p>
          </div>
        ))}
      </div>

      {loading ? (
        <Skeleton className="h-72 w-full rounded-xl" />
      ) : chartData.length === 0 ? (
        <EmptyState
          icon={GraduationCap}
          title="No graded assessments yet"
          description="Marks will appear here once the first assessment has been graded."
        />
      ) : (
        <ChartCard
          title="Assessment marks vs class average"
          description="Your score as a percentage of max marks against the class average"
        >
          <GroupedBarChart
            data={chartData}
            xKey="label"
            series={[
              { key: "you", color: course.color, label: "You" },
              { key: "avg", color: "#94A3B8", label: "Class average" },
            ]}
            height={240}
            valueFormatter={(v) => `${v}%`}
          />
        </ChartCard>
      )}

      <div className="overflow-hidden rounded-xl border border-border/70 bg-card shadow-card">
        <div className="border-b border-border/70 px-4 py-3">
          <h3 className="text-sm font-semibold text-foreground">Assessment weightage</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">Contribution of each assessment to the final grade</p>
        </div>
        <div className="overflow-x-auto scroll-slim">
          <Table>
            <TableHeader>
              <TableRow className="border-border/70 bg-muted/50/80 hover:bg-muted/50/80">
                <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Assessment
                </TableHead>
                <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Type
                </TableHead>
                <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Weight
                </TableHead>
                <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Max marks
                </TableHead>
                <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Due
                </TableHead>
                <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Status
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {assignments.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={6} className="px-4 py-8 text-center text-xs text-muted-foreground">
                    No assessments published for this course yet.
                  </TableCell>
                </TableRow>
              ) : (
                [...assignments]
                  .sort((a, b) => +parseISO(b.dueAt) - +parseISO(a.dueAt))
                  .map((a) => (
                    <TableRow key={a.id} className="border-border/60">
                      <TableCell className="max-w-[220px] truncate px-4 py-2.5 text-[12px] font-medium text-foreground">
                        {a.title}
                      </TableCell>
                      <TableCell className="px-4 py-2.5 text-[12px] capitalize text-muted-foreground">
                        {a.type.replace("_", " ")}
                      </TableCell>
                      <TableCell className="px-4 py-2.5 text-[12px] font-medium text-foreground">
                        {a.weightage}%
                      </TableCell>
                      <TableCell className="px-4 py-2.5 text-[12px] text-muted-foreground">{a.maxMarks}</TableCell>
                      <TableCell className="whitespace-nowrap px-4 py-2.5 text-[12px] text-muted-foreground">
                        {format(parseISO(a.dueAt), "MMM d, HH:mm")}
                      </TableCell>
                      <TableCell className="px-4 py-2.5">
                        <StatusBadge
                          tone={
                            a.status === "graded"
                              ? "success"
                              : a.status === "overdue"
                                ? "danger"
                                : a.status === "submitted"
                                  ? "success"
                                  : "info"
                          }
                        >
                          {a.status === "graded"
                            ? `Graded · ${a.grade ?? 0}/${a.maxMarks}`
                            : a.status === "submitted"
                              ? "Submitted"
                              : a.status === "overdue"
                                ? "Overdue"
                                : "Pending"}
                        </StatusBadge>
                      </TableCell>
                    </TableRow>
                  ))
              )}
            </TableBody>
          </Table>
        </div>
      </div>
    </div>
  );
}
