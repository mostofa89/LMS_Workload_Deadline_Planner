"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)

import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { useQuery } from "@tanstack/react-query";
import { Flag, Settings2 } from "lucide-react";
import { TableSkeleton } from "@/components/common/states";
import { DataTable } from "@/components/tables/data-table";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { api } from "@/lib/api";
import type { Assessment } from "@/types";
import { Plus } from "lucide-react";
import { AssessmentStatusBadge, TypeBadge, dueLabel, fmtDateTime } from "./instructor-shared";
import { AssessmentManageDialog } from "./assessment-manage-dialog";
import { MilestonesDialog } from "./milestones-dialog";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";
import { CourseSelect } from "@/components/common/course-select";

// ============================================================
// Assessments table — sortable DataTable of all assessments
// with search + course filtering, for the Assessments tab.
// ============================================================

export function AssessmentsTable({ onCreateClick }: { onCreateClick: () => void }) {
  const assessmentsQ = useQuery({ queryKey: ["assessments"], queryFn: () => api.getAssessments() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const [search, setSearch] = useState("");
  const [courseCode, setCourseCode] = useState<string>("all");
  const [manage, setManage] = useState<string | null>(null);
  const [milestones, setMilestones] = useState<{ id: string; title: string } | null>(null);

  const courses = coursesQ.data ?? [];

  const filtered = useMemo(() => {
    return (assessmentsQ.data ?? [])
      .filter((a) => (courseCode === "all" ? true : a.courseCode === courseCode))
      .filter((a) => matchesSearch(search, a.title, a.courseCode))
      .sort((a, b) => new Date(a.dueAt).getTime() - new Date(b.dueAt).getTime());
  }, [assessmentsQ.data, search, courseCode]);

  const columns = useMemo<ColumnDef<Assessment, unknown>[]>(
    () => [
      {
        accessorKey: "title",
        header: "Assessment",
        cell: ({ row }) => (
          <div className="min-w-[200px]">
            <p className="font-medium text-foreground">{row.original.title}</p>
            <p className="text-[11px] text-muted-foreground">{row.original.latePolicy}</p>
          </div>
        ),
      },
      {
        accessorKey: "courseCode",
        header: "Course",
        cell: ({ row }) => {
          const color = courses.find((c) => c.code === row.original.courseCode)?.color ?? "#1A56DB";
          return (
            <span className="inline-flex items-center gap-1.5 text-xs">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
              {row.original.courseCode}
            </span>
          );
        },
      },
      {
        accessorKey: "type",
        header: "Type",
        cell: ({ row }) => <TypeBadge type={row.original.type} />,
      },
      {
        accessorKey: "dueAt",
        header: "Due",
        cell: ({ row }) => (
          <div className="min-w-[140px]">
            <p className="text-xs text-foreground">{fmtDateTime(row.original.dueAt)}</p>
            <p className="text-[11px] text-muted-foreground">{dueLabel(row.original.dueAt)}</p>
          </div>
        ),
      },
      {
        id: "submissions",
        accessorFn: (a) => (a.totalStudents ? a.submissionsCount / a.totalStudents : 0),
        header: "Submissions",
        cell: ({ row }) => {
          const pct = row.original.totalStudents ? Math.round((row.original.submissionsCount / row.original.totalStudents) * 100) : 0;
          return (
            <div className="min-w-[140px]">
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-muted-foreground">
                  {row.original.submissionsCount}/{row.original.totalStudents}
                </span>
                <span className="font-medium text-foreground">{pct}%</span>
              </div>
              <Progress value={pct} className="mt-1 h-1.5" />
            </div>
          );
        },
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => <AssessmentStatusBadge status={row.original.status} />,
      },
      {
        accessorKey: "weightage",
        header: "Weight",
        cell: ({ row }) => <span className="text-xs font-medium text-foreground">{row.original.weightage}%</span>,
      },
      {
        id: "actions",
        header: () => <span className="sr-only">Actions</span>,
        enableSorting: false,
        cell: ({ row }) => (
          <div className="flex justify-end gap-1">
            {row.original.type === "project_milestone" && (
              <Button size="sm" variant="ghost" className="h-7 gap-1 px-2 text-[11px]" aria-label={`Milestones for ${row.original.title}`}
                onClick={() => setMilestones({ id: row.original.id, title: row.original.title })}>
                <Flag className="h-3 w-3" /> Milestones
              </Button>
            )}
            <Button size="sm" variant="outline" className="h-7 gap-1 bg-card px-2 text-[11px]" aria-label={`Manage ${row.original.title}`} onClick={() => setManage(row.original.id)}>
              <Settings2 className="h-3 w-3" /> Manage
            </Button>
          </div>
        ),
      },
    ],
    [courses],
  );

  if (assessmentsQ.isLoading || coursesQ.isLoading) return <TableSkeleton rows={6} />;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput value={search} onChange={setSearch} placeholder="Search assessments…" size="md" className="min-w-[200px] flex-1" />
        <CourseSelect value={courseCode} onValueChange={setCourseCode} courses={courses} allOption valueKey="code" triggerClassName="h-9 w-[190px] bg-card text-xs" itemClassName="text-xs" separator="—" />
        <Button size="sm" className="h-9 gap-1.5 bg-brand px-3 text-xs text-white hover:bg-brand/90" onClick={onCreateClick}>
          <Plus className="h-3.5 w-3.5" />
          Create assessment
        </Button>
      </div>
      <DataTable noun="assessments" data={filtered} columns={columns} emptyMessage="No assessments match your filters." />
      <AssessmentManageDialog id={manage} open={manage !== null} onOpenChange={(o) => !o && setManage(null)} />
      <MilestonesDialog assessmentId={milestones?.id ?? null} title={milestones?.title ?? ""} open={milestones !== null} onOpenChange={(o) => !o && setMilestones(null)} />
    </div>
  );
}
