"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ClipboardList } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, errorMessage } from "@/lib/api";
import type { Assessment, Course } from "@/types";
import { CourseSelect } from "@/components/common/course-select";

// ============================================================
// Create assessment dialog — assignment / quiz / exam / project
// milestone with late policy, calling api.createAssessment.
// ============================================================

const LATE_POLICIES = [
  "5%/24h, max 5 days",
  "10%/24h, max 3 days",
  "Timed, single attempt",
  "In-person exam",
  "None (team milestone)",
];
const LATE_POLICY_KEYS: Record<string, string> = {
  "5%/24h, max 5 days": "per_day_5",
  "10%/24h, max 3 days": "per_day_10",
  "Timed, single attempt": "no_late",
  "In-person exam": "no_late",
  "None (team milestone)": "default",
};

const TYPE_OPTIONS: { value: Assessment["type"]; label: string }[] = [
  { value: "assignment", label: "Assignment" },
  { value: "quiz", label: "Quiz" },
  { value: "exam", label: "Exam" },
  { value: "project_milestone", label: "Project milestone" },
  { value: "presentation", label: "Presentation" },
];

function toLocalInputValue(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function CreateAssessmentDialog({
  open, onOpenChange, courses,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  courses: Course[];
}) {
  const queryClient = useQueryClient();
  const [type, setType] = useState<Assessment["type"]>("assignment");
  const [title, setTitle] = useState("");
  const [courseId, setCourseId] = useState("");
  const [dueAt, setDueAt] = useState(() => toLocalInputValue(new Date(Date.now() + 7 * 86400000)));
  const [estimatedHours, setEstimatedHours] = useState("6");
  const [maxMarks, setMaxMarks] = useState("100");
  const [weightage, setWeightage] = useState("10");
  const [latePolicy, setLatePolicy] = useState(LATE_POLICIES[0]);

  const effectiveCourseId = courseId || courses[0]?.id || "";
  const course = courses.find((c) => c.id === effectiveCourseId);
  const valid = title.trim().length > 2 && effectiveCourseId && dueAt;

  const create = useMutation({
    mutationFn: () => {
      const payload: Omit<Assessment, "id" | "submissionsCount" | "status"> = {
        courseId: course!.id,
        courseCode: course!.code,
        title: title.trim(),
        type,
        dueAt: new Date(dueAt).toISOString(),
        estimatedHours: Number(estimatedHours) || 1,
        maxMarks: Number(maxMarks) || 100,
        weightage: Number(weightage) || 0,
        latePolicy: LATE_POLICY_KEYS[latePolicy] ?? "default",
        totalStudents: course!.enrolledStudents,
      };
      return api.createAssessment(payload);
    },
    onSuccess: (rec) => {
      toast.success("Assessment created", { description: `${rec.title} published to ${rec.courseCode}.` });
      queryClient.invalidateQueries({ queryKey: ["assessments"] });
      setTitle("");
      onOpenChange(false);
    },
    onError: (error) => toast.error("Could not create the assessment", { description: errorMessage(error) }),
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto scroll-slim sm:max-w-xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-base">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-soft text-brand">
              <ClipboardList className="h-3.5 w-3.5" />
            </span>
            Create assessment
          </DialogTitle>
          <DialogDescription>Assignments, quizzes, exams and project milestones share this flow.</DialogDescription>
        </DialogHeader>

        <div className="grid gap-4 py-1 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label className="text-xs">Type</Label>
            <Select value={type} onValueChange={(v) => setType(v as Assessment["type"])}>
              <SelectTrigger className="w-full text-xs"><SelectValue /></SelectTrigger>
              <SelectContent>
                {TYPE_OPTIONS.map((t) => (
                  <SelectItem key={t.value} value={t.value} className="text-xs">{t.label}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">Course</Label>
            <CourseSelect value={effectiveCourseId} onValueChange={setCourseId} courses={courses} triggerClassName="w-full text-xs" itemClassName="text-xs" separator="—" />
          </div>
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="as-title" className="text-xs">Title</Label>
            <Input id="as-title" placeholder="e.g. CNN Architecture Report" value={title} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="as-due" className="text-xs">Due date &amp; time</Label>
            <Input id="as-due" type="datetime-local" value={dueAt} onChange={(e) => setDueAt(e.target.value)} className="text-xs" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="as-hours" className="text-xs">Estimated student hours</Label>
            <Input id="as-hours" type="number" min={1} value={estimatedHours} onChange={(e) => setEstimatedHours(e.target.value)} className="text-xs" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="as-marks" className="text-xs">Max marks</Label>
            <Input id="as-marks" type="number" min={1} value={maxMarks} onChange={(e) => setMaxMarks(e.target.value)} className="text-xs" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="as-weight" className="text-xs">Weightage (%)</Label>
            <Input id="as-weight" type="number" min={0} max={100} value={weightage} onChange={(e) => setWeightage(e.target.value)} className="text-xs" />
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">Late policy</Label>
            <Select value={latePolicy} onValueChange={setLatePolicy}>
              <SelectTrigger className="w-full text-xs"><SelectValue /></SelectTrigger>
              <SelectContent>
                {LATE_POLICIES.map((p) => (
                  <SelectItem key={p} value={p} className="text-xs">{p}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button
            size="sm"
            className="bg-brand text-white hover:bg-brand/90"
            disabled={!valid || create.isPending}
            onClick={() => create.mutate()}
          >
            {create.isPending ? "Publishing…" : "Publish assessment"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
