"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { EXAM_ROOMS, durationLabel } from "./registrar-shared";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Slider } from "@/components/ui/slider";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { X, TriangleAlert } from "lucide-react";
import { CourseSelect } from "@/components/common/course-select";

// ============================================================
// Registrar — Create Exam form with validation & clash check
// ============================================================

interface FormState {
  courseId: string;
  date: string;
  startTime: string;
  duration: number;
  room: string;
  seats: string;
  invigilators: string[];
}

const INITIAL: FormState = {
  courseId: "",
  date: "",
  startTime: "09:00",
  duration: 120,
  room: "",
  seats: "150",
  invigilators: [],
};

export function CreateExamForm() {
  const queryClient = useQueryClient();
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const examsQ = useQuery({ queryKey: ["exams"], queryFn: () => api.getExams() });
  const [form, setForm] = useState<FormState>(INITIAL);
  const [errors, setErrors] = useState<Partial<Record<keyof FormState, string>>>({});
  const [invigilatorInput, setInvigilatorInput] = useState("");

  const courses = coursesQ.data ?? [];
  const selectedCourse = courses.find((c) => c.id === form.courseId);

  /** Inline room-conflict check: same date + start time + room. */
  const conflictWith = useMemo(() => {
    if (!form.date || !form.room) return undefined;
    return (examsQ.data ?? []).find(
      (e) => e.date.slice(0, 10) === form.date && e.startTime === form.startTime && e.room === form.room,
    );
  }, [examsQ.data, form.date, form.room, form.startTime]);

  const createMut = useMutation({
    mutationFn: () =>
      api.createExam({
        courseCode: selectedCourse!.code,
        date: form.date,
        startTime: form.startTime,
        durationMinutes: form.duration,
        room: form.room,
        seats: Number(form.seats) || undefined,
        invigilators: form.invigilators,
      }),
    onSuccess: (exam) => {
      queryClient.invalidateQueries({ queryKey: ["exams"] });
      toast.success("Exam created", {
        description: `${exam.courseCode} scheduled on ${exam.date.slice(0, 10)} at ${exam.startTime} in ${exam.room}. Visible in the timetable as a draft.`,
      });
      setForm(INITIAL);
      setErrors({});
    },
    onError: () => toast.error("Could not create the exam. Please try again."),
  });

  const addInvigilator = () => {
    const name = invigilatorInput.trim();
    if (!name) return;
    if (form.invigilators.includes(name)) {
      toast.error("Invigilator already added");
      return;
    }
    setForm((f) => ({ ...f, invigilators: [...f.invigilators, name] }));
    setInvigilatorInput("");
  };

  const validate = (): boolean => {
    const next: Partial<Record<keyof FormState, string>> = {};
    if (!form.courseId) next.courseId = "Select a course";
    if (!form.date) next.date = "Choose an exam date";
    if (!form.room) next.room = "Choose a room";
    if (!form.seats || Number(form.seats) <= 0) next.seats = "Seats must be a positive number";
    if (form.invigilators.length === 0) next.invigilators = "Add at least one invigilator";
    setErrors(next);
    if (Object.keys(next).length) {
      toast.error("Please fix the highlighted fields");
      return false;
    }
    return true;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    createMut.mutate();
  };

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <div className="grid gap-4 md:grid-cols-2">
        {/* Course */}
        <div className="space-y-1.5">
          <Label htmlFor="exam-course" className="text-xs">Course *</Label>
          <CourseSelect value={form.courseId} onValueChange={(v) => setForm((f) => ({ ...f, courseId: v }))} courses={courses} id="exam-course" triggerClassName="h-9 bg-card text-xs" itemClassName="text-xs" separator="—" invalid={!!errors.courseId} />
          {errors.courseId && <p className="text-[11px] text-danger">{errors.courseId}</p>}
          {selectedCourse && (
            <p className="text-[11px] text-muted-foreground">{selectedCourse.enrolledStudents} students enrolled</p>
          )}
        </div>

        {/* Date */}
        <div className="space-y-1.5">
          <Label htmlFor="exam-date" className="text-xs">Date *</Label>
          <Input
            id="exam-date"
            type="date"
            className="h-9 bg-card text-xs"
            value={form.date}
            onChange={(e) => setForm((f) => ({ ...f, date: e.target.value }))}
            aria-invalid={!!errors.date}
          />
          {errors.date && <p className="text-[11px] text-danger">{errors.date}</p>}
        </div>

        {/* Start time */}
        <div className="space-y-1.5">
          <Label htmlFor="exam-start" className="text-xs">Start time</Label>
          <Input
            id="exam-start"
            type="time"
            className="h-9 bg-card text-xs"
            value={form.startTime}
            onChange={(e) => setForm((f) => ({ ...f, startTime: e.target.value }))}
          />
        </div>

        {/* Duration */}
        <div className="space-y-1.5">
          <Label htmlFor="exam-duration" className="text-xs">
            Duration — <span className="font-medium text-foreground">{durationLabel(form.duration)}</span>
          </Label>
          <Slider
            id="exam-duration"
            min={30}
            max={240}
            step={15}
            value={[form.duration]}
            onValueChange={(v) => setForm((f) => ({ ...f, duration: v[0] }))}
          />
          <p className="text-[11px] text-muted-foreground">30 minutes to 4 hours</p>
        </div>

        {/* Room */}
        <div className="space-y-1.5">
          <Label htmlFor="exam-room" className="text-xs">Room *</Label>
          <Select value={form.room} onValueChange={(v) => setForm((f) => ({ ...f, room: v }))}>
            <SelectTrigger id="exam-room" className="h-9 bg-card text-xs" aria-invalid={!!errors.room}>
              <SelectValue placeholder="Select room" />
            </SelectTrigger>
            <SelectContent>
              {EXAM_ROOMS.map((r) => (
                <SelectItem key={r} value={r} className="text-xs">{r}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          {errors.room && <p className="text-[11px] text-danger">{errors.room}</p>}
        </div>

        {/* Seats */}
        <div className="space-y-1.5">
          <Label htmlFor="exam-seats" className="text-xs">Seats *</Label>
          <Input
            id="exam-seats"
            type="number"
            min={1}
            className="h-9 bg-card text-xs"
            value={form.seats}
            onChange={(e) => setForm((f) => ({ ...f, seats: e.target.value }))}
            aria-invalid={!!errors.seats}
          />
          {errors.seats && <p className="text-[11px] text-danger">{errors.seats}</p>}
        </div>
      </div>

      {/* Invigilators multi-chip input */}
      <div className="space-y-1.5">
        <Label htmlFor="exam-invigilators" className="text-xs">Invigilators *</Label>
        <div className="flex gap-2">
          <Input
            id="exam-invigilators"
            className="h-9 flex-1 bg-card text-xs"
            placeholder="e.g. Dr. L. Fischer — press Enter to add"
            value={invigilatorInput}
            onChange={(e) => setInvigilatorInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                addInvigilator();
              }
            }}
          />
          <Button type="button" variant="outline" size="sm" className="h-9 bg-card text-xs" onClick={addInvigilator}>
            Add
          </Button>
        </div>
        {form.invigilators.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-1">
            {form.invigilators.map((i) => (
              <span
                key={i}
                className="inline-flex items-center gap-1 rounded-full bg-brand-soft px-2 py-0.5 text-[11px] font-medium text-brand"
              >
                {i}
                <button
                  type="button"
                  aria-label={`Remove ${i}`}
                  className="rounded-full hover:text-danger"
                  onClick={() => setForm((f) => ({ ...f, invigilators: f.invigilators.filter((x) => x !== i) }))}
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        )}
        {errors.invigilators && <p className="text-[11px] text-danger">{errors.invigilators}</p>}
      </div>

      {/* Room conflict warning */}
      {conflictWith && (
        <div className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning-soft/70 p-3" role="alert">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          <p className="text-[11px] leading-relaxed text-foreground">
            Room conflict with <span className="font-semibold">{conflictWith.courseCode} · {conflictWith.room} · {conflictWith.startTime}</span>.
            Choose another room or time slot.
          </p>
        </div>
      )}

      <div className="flex justify-end gap-2 border-t border-border/70 pt-4">
        <Button
          type="button"
          variant="outline"
          className="h-8 bg-card text-xs"
          onClick={() => {
            setForm(INITIAL);
            setErrors({});
          }}
        >
          Clear
        </Button>
        <Button
          type="submit"
          className="h-8 bg-brand text-xs text-white hover:bg-brand/90"
          disabled={createMut.isPending || !!conflictWith}
        >
          {createMut.isPending ? "Creating…" : "Create exam"}
        </Button>
      </div>
    </form>
  );
}
