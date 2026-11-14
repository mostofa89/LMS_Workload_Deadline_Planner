"use client";

import { useQuery } from "@tanstack/react-query";
import { Download, FileSpreadsheet, FileText, Filter, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { ReportFilters, ReportTypeId } from "./report-data";
import { CourseSelect } from "@/components/common/course-select";

// ============================================================
// Feature F23 / FR-23 — Report Export (Owner: Member 4).
// Report generation form: period, course (or student for a progress report), export format.
// The server builds the file.
// ============================================================

export function ReportForm({
  typeId,
  filters,
  onChange,
  onGenerate,
  generating,
}: {
  typeId: ReportTypeId;
  filters: ReportFilters;
  onChange: (patch: Partial<ReportFilters>) => void;
  onGenerate: () => void;
  generating: boolean;
}) {
  const progress = typeId === "student_progress";
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses, enabled: !progress });
  const courses = coursesQ.data ?? [];
  // F23: students the caller may export a progress report for (advisees / linked students).
  const studentsQ = useQuery({ queryKey: ["report-students"], queryFn: api.getReportStudents, enabled: progress });
  const students = studentsQ.data ?? [];

  return (
    <div className="space-y-5">
      {/* Date range */}
      <fieldset>
        <legend className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-foreground">
          <Filter className="h-3.5 w-3.5 text-brand" /> Reporting period
        </legend>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="report-from" className="text-[11px] text-muted-foreground">From</Label>
            <Input
              id="report-from"
              type="date"
              value={filters.from}
              max={filters.to}
              onChange={(e) => onChange({ from: e.target.value })}
              className="bg-card text-xs"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="report-to" className="text-[11px] text-muted-foreground">To</Label>
            <Input
              id="report-to"
              type="date"
              value={filters.to}
              min={filters.from}
              onChange={(e) => onChange({ to: e.target.value })}
              className="bg-card text-xs"
            />
          </div>
        </div>
      </fieldset>

      {/* Dimension filters */}
      <fieldset>
        <legend className="mb-2 text-xs font-semibold text-foreground">Filters</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          {progress ? (
          <div className="space-y-1.5">
            <Label className="text-[11px] text-muted-foreground">Student</Label>
            <Select value={filters.student} onValueChange={(v) => onChange({ student: v })}>
              <SelectTrigger className="bg-card text-xs" aria-label="Student">
                <SelectValue placeholder="Choose a student" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all" disabled>Choose a student</SelectItem>
                {students.map((s) => (
                  <SelectItem key={s.id} value={s.id}>
                    {s.name}{s.studentId ? ` · ${s.studentId}` : ""}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {studentsQ.isSuccess && students.length === 0 && (
              <p className="text-[11px] text-muted-foreground">No student has shared enough with you to export a report yet.</p>
            )}
          </div>
          ) : (
          <div className="space-y-1.5">
            <Label className="text-[11px] text-muted-foreground">Course</Label>
            <CourseSelect value={filters.course} onValueChange={(v) => onChange({ course: v })} courses={courses} allOption triggerClassName="bg-card text-xs" ariaLabel="Course filter" />
          </div>
          )}
        </div>
      </fieldset>

      {/* Format */}
      <fieldset>
        <legend className="mb-2 text-xs font-semibold text-foreground">Export format</legend>
        <RadioGroup
          value={filters.format}
          onValueChange={(v) => onChange({ format: v as ReportFilters["format"] })}
          className="grid grid-cols-2 gap-3"
        >
          {(
            [
              { value: "pdf", label: "PDF document", desc: "Formatted, print-ready", icon: FileText },
              { value: "excel", label: "Excel workbook", desc: "Raw data, .xlsx", icon: FileSpreadsheet },
            ] as const
          ).map((opt) => (
            <Label
              key={opt.value}
              htmlFor={`fmt-${opt.value}`}
              className={cn(
                "flex cursor-pointer items-start gap-3 rounded-xl border p-3.5 transition-colors",
                filters.format === opt.value ? "border-brand bg-brand-soft/50 ring-1 ring-brand/40" : "border-border/70 bg-card hover:border-brand/40",
              )}
            >
              <RadioGroupItem id={`fmt-${opt.value}`} value={opt.value} className="mt-0.5" />
              <span className="min-w-0">
                <span className="flex items-center gap-1.5 text-[13px] font-semibold text-foreground">
                  <opt.icon className="h-3.5 w-3.5 text-brand" /> {opt.label}
                </span>
                <span className="mt-0.5 block text-[11px] text-muted-foreground">{opt.desc}</span>
              </span>
            </Label>
          ))}
        </RadioGroup>
      </fieldset>

      <Button onClick={onGenerate} disabled={generating} className="w-full bg-brand text-white hover:bg-brand/90 sm:w-auto">
        {generating ? (
          <>
            <Download className="h-4 w-4 animate-bounce" /> Compiling report…
          </>
        ) : (
          <>
            <Sparkles className="h-4 w-4" /> Generate preview
          </>
        )}
      </Button>
    </div>
  );
}
