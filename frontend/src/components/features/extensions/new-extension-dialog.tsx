"use client";

// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)

import { useMemo, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, FileText, Hourglass, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";
import { formatDateTime } from "@/components/features/assignments/shared";
import type { Assignment } from "@/types";

// ============================================================
// NewExtensionDialog (student) — request an extension for a
// pending/overdue assignment with validation + doc attachment.
// ============================================================

const MIN_REASON = 30;
const MAX_REASON = 500;

export function NewExtensionDialog({
  open, onOpenChange, assignments, preselectedAssignmentId, studentId, studentName,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  assignments: Assignment[];
  preselectedAssignmentId?: string | null;
  studentId: string;
  studentName: string;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent key={preselectedAssignmentId ?? "blank"} className="max-h-[90vh] overflow-y-auto scroll-slim sm:max-w-lg">
          <ExtensionFormBody
            preselectedAssignmentId={preselectedAssignmentId}
            assignments={assignments}
            studentId={studentId}
            studentName={studentName}
            onClose={() => onOpenChange(false)}
          />
        </DialogContent>
      )}
    </Dialog>
  );
}

function ExtensionFormBody({
  preselectedAssignmentId, assignments, studentId, studentName, onClose,
}: {
  preselectedAssignmentId?: string | null;
  assignments: Assignment[];
  studentId: string;
  studentName: string;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const docInputRef = useRef<HTMLInputElement>(null);

  const eligible = useMemo(
    () => assignments.filter((a) => a.status === "pending" || a.status === "overdue"),
    [assignments],
  );

  // fresh initial state on every mount (dialog unmounts content when closed)
  const [assignmentId, setAssignmentId] = useState<string>(
    preselectedAssignmentId && eligible.some((a) => a.id === preselectedAssignmentId) ? preselectedAssignmentId : "",
  );
  const [requestedDate, setRequestedDate] = useState("");
  const [reason, setReason] = useState("");
  const [doc, setDoc] = useState<{ name: string; size: string; file: File } | null>(null);
  const [errors, setErrors] = useState<{ assignment?: string; date?: string; reason?: string }>({});

  const selected = eligible.find((a) => a.id === assignmentId);

  const createMutation = useMutation({
    mutationFn: () =>
      api.createExtensionRequest({
        assignmentId: selected!.id,
        requestedDeadline: new Date(`${requestedDate}T23:59:00`).toISOString(),
        reason: reason.trim(),
        file: doc?.file ?? null,
      }),
    onSuccess: (req) => {
      toast.success("Extension request submitted", {
        description: `Your request for “${req.assignmentTitle}” is now pending review.`,
      });
      queryClient.invalidateQueries({ queryKey: ["extensions"] });
      onClose();
    },
    onError: (e) => toast.error("Could not submit request", { description: errorMessage(e) }),
  });

  const validate = (): boolean => {
    const next: typeof errors = {};
    if (!selected) next.assignment = "Select the assignment you need an extension for.";
    if (!requestedDate) {
      next.date = "Choose a requested deadline.";
    } else if (selected) {
      const deadlineDay = new Date(selected.dueAt);
      deadlineDay.setHours(23, 59, 59, 0);
      if (new Date(`${requestedDate}T23:59:00`).getTime() <= deadlineDay.getTime()) {
        next.date = `Requested deadline must be after the current deadline (${formatDateTime(selected.dueAt)}).`;
      }
    }
    if (reason.trim().length < MIN_REASON) {
      next.reason = `Reason must be at least ${MIN_REASON} characters (${reason.trim().length}/${MIN_REASON}).`;
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handleSubmit = () => {
    if (!validate()) {
      toast.error("Please fix the highlighted fields");
      return;
    }
    createMutation.mutate();
  };

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2 text-base">
          <Hourglass className="h-4 w-4 text-brand" />
          New extension request
        </DialogTitle>
        <DialogDescription>
          Requests go to the course instructor for review. Attach evidence where possible — it speeds up approval.
        </DialogDescription>
      </DialogHeader>

        <div className="space-y-4 py-1">
          {/* assignment select */}
          <div className="space-y-1.5">
            <Label htmlFor="ext-assignment">Assignment</Label>
            <Select value={assignmentId} onValueChange={(v) => { setAssignmentId(v); setErrors((e) => ({ ...e, assignment: undefined, date: undefined })); }}>
              <SelectTrigger id="ext-assignment" className="bg-card" aria-label="Select assignment">
                <SelectValue placeholder="Select a pending or overdue assignment" />
              </SelectTrigger>
              <SelectContent>
                {eligible.map((a) => (
                  <SelectItem key={a.id} value={a.id}>
                    {a.courseCode} — {a.title}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {errors.assignment && <p className="text-[11px] font-medium text-danger" role="alert">{errors.assignment}</p>}
          </div>

          {/* current deadline (read-only) */}
          <div className="space-y-1.5">
            <Label>Current deadline</Label>
            <div className="flex items-center gap-2 rounded-lg border border-border/70 bg-muted/40 px-3 py-2 text-xs">
              <CalendarClock className="h-3.5 w-3.5 text-muted-foreground" />
              {selected ? (
                <span className="font-medium text-foreground">{formatDateTime(selected.dueAt)}</span>
              ) : (
                <span className="text-muted-foreground">Select an assignment first</span>
              )}
            </div>
          </div>

          {/* requested deadline */}
          <div className="space-y-1.5">
            <Label htmlFor="ext-date">Requested deadline</Label>
            <Input
              id="ext-date"
              type="date"
              value={requestedDate}
              min={selected ? new Date(selected.dueAt).toISOString().slice(0, 10) : undefined}
              onChange={(e) => { setRequestedDate(e.target.value); setErrors((er) => ({ ...er, date: undefined })); }}
              className="bg-card"
              aria-invalid={!!errors.date}
            />
            {errors.date && <p className="text-[11px] font-medium text-danger" role="alert">{errors.date}</p>}
          </div>

          {/* reason */}
          <div className="space-y-1.5">
            <Label htmlFor="ext-reason">Reason</Label>
            <Textarea
              id="ext-reason"
              value={reason}
              onChange={(e) => { setReason(e.target.value.slice(0, MAX_REASON)); setErrors((er) => ({ ...er, reason: undefined })); }}
              rows={4}
              placeholder={`Explain why you need more time (min ${MIN_REASON} characters) — e.g. illness, clashes, technical issues…`}
              aria-invalid={!!errors.reason}
            />
            <div className="flex items-center justify-between">
              {errors.reason ? (
                <p className="text-[11px] font-medium text-danger" role="alert">{errors.reason}</p>
              ) : (
                <p className="text-[11px] text-muted-foreground">Be specific — instructors see this text first.</p>
              )}
              <span className={`text-[11px] ${reason.length >= MAX_REASON ? "text-danger" : "text-muted-foreground"}`}>
                {reason.length}/{MAX_REASON}
              </span>
            </div>
          </div>

          {/* supporting document */}
          <div className="space-y-1.5">
            <Label>Supporting document (optional)</Label>
            {doc ? (
              <div className="flex items-center gap-2 rounded-lg border border-border/70 bg-card px-3 py-2">
                <FileText className="h-4 w-4 shrink-0 text-info" />
                <span className="min-w-0 flex-1 truncate text-xs font-medium text-foreground">{doc.name}</span>
                <span className="shrink-0 text-[10px] text-muted-foreground">{doc.size}</span>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-6 w-6 text-muted-foreground hover:text-danger"
                  aria-label={`Remove ${doc.name}`}
                  onClick={() => setDoc(null)}
                >
                  <X className="h-3.5 w-3.5" />
                </Button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => docInputRef.current?.click()}
                className="flex w-full items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-muted/30 px-3 py-3 text-xs text-muted-foreground transition-colors hover:border-brand/50 hover:bg-brand-soft/30 hover:text-foreground"
              >
                <FileText className="h-3.5 w-3.5" />
                Attach a medical note, letter or screenshot
              </button>
            )}
            <input
              ref={docInputRef}
              type="file"
              className="sr-only"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) {
                  setDoc({ name: f.name, file: f, size: f.size > 1024 * 1024 ? `${(f.size / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(f.size / 1024))} KB` });
                  toast.info("Document attached", { description: f.name });
                }
                e.target.value = "";
              }}
            />
          </div>
        </div>

        <DialogFooter className="gap-2">
          <Button variant="outline" className="bg-card" onClick={onClose} disabled={createMutation.isPending}>
            Cancel
          </Button>
          <Button
            className="bg-brand text-white hover:bg-brand/90"
            onClick={handleSubmit}
            disabled={createMutation.isPending}
          >
            {createMutation.isPending ? (
              <>
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" aria-hidden />
                Submitting…
              </>
            ) : (
              "Submit request"
            )}
          </Button>
        </DialogFooter>
    </>
  );
}
