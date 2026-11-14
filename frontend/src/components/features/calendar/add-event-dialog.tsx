"use client";

// Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)

import { useState } from "react";
import { CalendarPlus } from "lucide-react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import type { CalendarEvent, Course, EventType } from "@/types";
import { TYPE_LABELS } from "./calendar-utils";
import { CourseSelect } from "@/components/common/course-select";
import { DialogActions } from "@/components/common/dialog-actions";
import { FormError } from "@/components/common/form-error";

// ============================================================
// "Add event" dialog — title, type, course, date & time.
// The inner form is remounted on every open, so fields always
// start clean (and dateClick pre-fills the picked day).
// ============================================================

export const EVENT_TYPES: EventType[] = ["assignment", "quiz", "exam", "project_milestone", "presentation", "study_session"];

interface AddEventDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  courses: Course[];
  defaultDate?: string; // YYYY-MM-DD
  onCreate: (event: CalendarEvent) => void;
}

export function AddEventDialog(props: AddEventDialogProps) {
  if (!props.open) return null;
  return <AddEventDialogInner key={props.defaultDate ?? "today"} {...props} />;
}

function AddEventDialogInner({ onOpenChange, courses, defaultDate, onCreate }: AddEventDialogProps) {
  const [title, setTitle] = useState("");
  const [type, setType] = useState<EventType>("study_session");
  const [courseId, setCourseId] = useState(courses[0]?.id ?? "");
  const [date, setDate] = useState(defaultDate ?? new Date().toISOString().slice(0, 10));
  const [time, setTime] = useState("09:00");
  const [error, setError] = useState<string | null>(null);

  const submit = () => {
    if (!title.trim()) return setError("Please give the event a title.");
    if (!date) return setError("Please pick a date.");
    if (!time) return setError("Please pick a time.");
    const course = courses.find((c) => c.id === courseId) ?? courses[0];
    if (!course) return setError("Please choose a course.");

    const start = new Date(`${date}T${time}:00`);
    const durationHours = type === "study_session" ? 2 : 1;
    const end = new Date(start.getTime() + durationHours * 3600_000);

    onCreate({
      id: `ev-local-${Date.now()}`,
      title: title.trim(),
      type,
      courseId: course.id,
      courseCode: course.code,
      courseColor: course.color,
      start: start.toISOString(),
      end: end.toISOString(),
      allDay: false,
      status: "upcoming",
      description: "Added manually via the deadline calendar.",
    });

    toast.success("Event added", { description: `${title.trim()} · ${course.code} · ${date} ${time}` });
    onOpenChange(false);
  };

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-sm font-semibold">
            <CalendarPlus className="h-4 w-4 text-brand" /> Add event
          </DialogTitle>
          <DialogDescription>
            Personal events appear instantly on your deadline calendar.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 py-1">
          <div className="grid gap-1.5">
            <Label htmlFor="ev-title" className="text-xs">Title</Label>
            <Input
              id="ev-title" value={title} placeholder="e.g. ML lab revision — deep work"
              onChange={(e) => { setTitle(e.target.value); setError(null); }}
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1.5">
              <Label className="text-xs">Type</Label>
              <Select value={type} onValueChange={(v) => setType(v as EventType)}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {EVENT_TYPES.map((t) => (
                    <SelectItem key={t} value={t}>{TYPE_LABELS[t]}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label className="text-xs">Course</Label>
              <CourseSelect value={courseId} onValueChange={setCourseId} courses={courses} />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="ev-date" className="text-xs">Date</Label>
              <Input id="ev-date" type="date" value={date} onChange={(e) => { setDate(e.target.value); setError(null); }} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="ev-time" className="text-xs">Time</Label>
              <Input id="ev-time" type="time" value={time} onChange={(e) => { setTime(e.target.value); setError(null); }} />
            </div>
          </div>

          <FormError error={error} />
        </div>

        <DialogActions onCancel={() => onOpenChange(false)} onConfirm={submit}>Add event</DialogActions>
      </DialogContent>
    </Dialog>
  );
}
