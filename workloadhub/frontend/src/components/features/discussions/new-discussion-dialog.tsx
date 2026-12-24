"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessageSquarePlus } from "lucide-react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";
import type { Course } from "@/types";
import { CourseSelect } from "@/components/common/course-select";
import { DialogActions } from "@/components/common/dialog-actions";
import { FormError } from "@/components/common/form-error";

// ============================================================
// "New discussion" dialog — course, title, body.
// ============================================================

interface NewDiscussionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  courses: Course[];
}

export function NewDiscussionDialog(props: NewDiscussionDialogProps) {
  if (!props.open) return null;
  return <NewDiscussionDialogInner {...props} />;
}

function NewDiscussionDialogInner({ onOpenChange, courses }: NewDiscussionDialogProps) {
  const qc = useQueryClient();
  const [courseId, setCourseId] = useState(courses[0]?.id ?? "");
  const [assignmentId, setAssignmentId] = useState("");
  const assignmentsQ = useQuery({ queryKey: ["assignments"], queryFn: api.getAssignments });
  const forCourse = (assignmentsQ.data ?? []).filter((a) => a.courseId === courseId);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () => api.createDiscussion({ assignmentId, title: title.trim(), body: body.trim(), tags: [] }),
    onSuccess: (d) => {
      qc.invalidateQueries({ queryKey: ["discussions"] });
      toast.success("Discussion posted", { description: `"${d.title}" is live in ${d.courseCode}.` });
      onOpenChange(false);
    },
    onError: (e) => setError(errorMessage(e, "Couldn't post the discussion.")),
  });

  const submit = () => {
    if (!courseId) return setError("Please choose a course.");
    if (!assignmentId) return setError("Please choose the assignment your question is about.");
    if (!title.trim()) return setError("Please enter a title.");
    if (body.trim().length < 10) return setError("Please describe your question (at least 10 characters).");
    setError(null);
    create.mutate();
  };

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-sm font-semibold">
            <MessageSquarePlus className="h-4 w-4 text-brand" /> New discussion
          </DialogTitle>
          <DialogDescription>Ask classmates, TAs and instructors — replies usually arrive fast.</DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 py-1">
          <div className="grid gap-1.5">
            <Label className="text-xs">Course</Label>
            <CourseSelect value={courseId} onValueChange={(v) => { setCourseId(v); setAssignmentId(""); }} courses={courses} />
          </div>
          <div className="grid gap-1.5">
            <Label className="text-xs">Assignment</Label>
            <Select value={assignmentId} onValueChange={setAssignmentId}>
              <SelectTrigger className="w-full"><SelectValue placeholder={assignmentsQ.isLoading ? "Loading…" : forCourse.length ? "Select assignment" : "No assignments in this course"} /></SelectTrigger>
              <SelectContent>
                {forCourse.map((a) => (
                  <SelectItem key={a.id} value={a.id}>{a.title}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="d-title" className="text-xs">Title</Label>
            <Input
              id="d-title" value={title} placeholder="e.g. Why does my backprop loss explode?"
              onChange={(e) => { setTitle(e.target.value); setError(null); }}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="d-body" className="text-xs">Body</Label>
            <Textarea
              id="d-body" value={body} placeholder="Describe the problem, what you tried, and expected behaviour…"
              className="min-h-[90px] text-xs"
              onChange={(e) => { setBody(e.target.value); setError(null); }}
            />
          </div>
          <FormError error={error} />
        </div>

        <DialogActions onCancel={() => onOpenChange(false)} onConfirm={submit} disabled={create.isPending}>{create.isPending ? "Posting…" : "Post discussion"}</DialogActions>
      </DialogContent>
    </Dialog>
  );
}
