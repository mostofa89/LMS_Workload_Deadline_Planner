"use client";

// Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CalendarClock, CheckCircle2, Clock, ExternalLink, FileText, History, ShieldAlert } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";
import type { GradingQueueItem } from "@/types";
import { fmtDateTime, initialsOf, QueueStatusBadge, timeAgo } from "../instructor-shared";

// ============================================================
// Grading panel — right pane of the grading workspace.
// Shows submission meta + penalty math, marks & feedback
// entry, draft / approve mutations and a graded summary.
// ============================================================

/** Waive a late penalty with a recorded reason (F8). The server checks penalty.waive and audits it. */
function WaivePenalty({ item }: { item: GradingQueueItem }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const waive = useMutation({
    mutationFn: () => api.waiveLatePenalty(item.submissionId, reason.trim()),
    onSuccess: () => {
      toast.success("Late penalty waived", { description: `${item.studentName} · reason recorded` });
      setOpen(false);
      queryClient.invalidateQueries({ queryKey: ["grading-queue"] });
    },
    onError: (e) => toast.error("Couldn't waive the penalty", { description: errorMessage(e) }),
  });
  if (item.waived) {
    return <p className="mt-2 text-[11px] text-success">Late penalty waived{item.waiverReason ? `: ${item.waiverReason}` : ""}</p>;
  }
  if (!item.late || !item.penalty) return null;
  return open ? (
    <div className="mt-2 grid gap-2 rounded-lg border border-border/60 p-2.5">
      <Label htmlFor="waive-reason" className="text-[11px]">Reason for waiving (recorded in the audit log)</Label>
      <Textarea id="waive-reason" rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} className="text-xs" placeholder="For example: documented illness" />
      <div className="flex gap-2">
        <Button size="sm" className="h-7 bg-brand text-[11px] text-white" disabled={reason.trim().length < 5 || waive.isPending} onClick={() => waive.mutate()}>
          {waive.isPending ? "Waiving…" : "Waive penalty"}
        </Button>
        <Button size="sm" variant="ghost" className="h-7 text-[11px]" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
    </div>
  ) : (
    <Button size="sm" variant="outline" className="mt-2 h-7 text-[11px]" onClick={() => setOpen(true)}>Waive late penalty…</Button>
  );
}

// The parent remounts this panel per submission (key=submissionId),
// so state is safely initialised from props without sync effects.
export function GradingPanel({ item }: { item: GradingQueueItem | undefined }) {
  const queryClient = useQueryClient();
  const [marks, setMarks] = useState(() => (item?.marks !== undefined ? String(item.marks) : ""));
  const [feedback, setFeedback] = useState(() => item?.feedback ?? "");
  const [summaryMode, setSummaryMode] = useState(() => item?.status === "approved");

  const mutate = useMutation({
    // The server records the raw mark and applies any late penalty itself.
    mutationFn: ({ approve }: { approve: boolean }) => {
      void approve;
      const value = Math.min(Math.max(0, Number(marks) || 0), item!.maxMarks);
      return api.gradeSubmission(item!.submissionId, value, feedback.trim());
    },
    onSuccess: (_rec, vars) => {
      if (vars.approve) {
        toast.success("Grade published", { description: `${item?.studentName} · ${item?.assignmentTitle}` });
        setSummaryMode(true);
      } else {
        toast.info("Draft saved", { description: "Marks stored privately — approve to publish." });
      }
      queryClient.invalidateQueries({ queryKey: ["grading-queue"] });
    },
    onError: (e) => toast.error("Grading failed", { description: errorMessage(e) }),
  });

  if (!item) {
    return (
      <EmptyState
        icon={CheckCircle2}
        title="Select a submission"
        description="Pick a submission from the queue to review files, enter marks and publish feedback."
        className="h-full"
      />
    );
  }

  const max = item.maxMarks;
  const marksValue = Number(marks);
  const marksValid = marks !== "" && Number.isFinite(marksValue) && marksValue >= 0 && marksValue <= max;
  const isApproved = item.status === "approved";

  return (
    <div className="flex h-full flex-col gap-4">
      {/* Submission meta */}
      <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-brand-soft text-xs font-semibold text-brand">
              {initialsOf(item.studentName)}
            </div>
            <div>
              <h3 className="text-sm font-semibold text-foreground">{item.studentName}</h3>
              <p className="text-[11px] text-muted-foreground">
                {item.studentId} · {item.courseCode} · {item.assignmentTitle}
              </p>
            </div>
          </div>
          <QueueStatusBadge item={item} />
        </div>

        <div className="mt-3 grid gap-2 sm:grid-cols-3">
          <div className="rounded-lg bg-muted/60 p-2.5">
            <p className="flex items-center gap-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
              <CalendarClock className="h-3 w-3" /> Original deadline
            </p>
            <p className="mt-0.5 text-xs font-medium text-foreground">{fmtDateTime(item.dueAt)}</p>
          </div>
          <div className="rounded-lg bg-muted/60 p-2.5">
            <p className="flex items-center gap-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
              <Clock className="h-3 w-3" /> Submitted
            </p>
            <p className="mt-0.5 text-xs font-medium text-foreground">
              {fmtDateTime(item.submittedAt)} <span className="font-normal text-muted-foreground">({timeAgo(item.submittedAt)})</span>
            </p>
          </div>
          <div className={`rounded-lg p-2.5 ${item.late ? "bg-danger-soft" : "bg-success-soft"}`}>
            <p className="flex items-center gap-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
              <ShieldAlert className={`h-3 w-3 ${item.late ? "text-danger" : "text-success"}`} /> Late status
            </p>
            <p className={`mt-0.5 text-xs font-medium ${item.late ? "text-danger" : "text-success"}`}>
              {item.late ? `${item.lateByHours}h late · -${item.penalty}% penalty` : "On time · no penalty"}
            </p>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-1.5 rounded-lg border border-border/60 bg-brand-soft/40 px-3 py-2 text-[11px]">
          <History className="h-3 w-3 text-brand" />
          <span className="font-medium text-foreground">
            Max {item.maxMarks}
            {item.late && item.penalty ? ` · Late penalty -${item.penalty}% is applied to the mark you enter` : " · No adjustment"}
          </span>
        </div>
        <WaivePenalty item={item} />
      </div>

      {isApproved && summaryMode ? (
        /* ---------- graded summary ---------- */
        <div className="flex flex-1 flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
          <div className="flex flex-1 flex-col items-center justify-center py-6 text-center">
            <span className="flex h-12 w-12 items-center justify-center rounded-full bg-success-soft">
              <CheckCircle2 className="h-6 w-6 text-success" />
            </span>
            <p className="mt-3 text-xs uppercase tracking-wide text-muted-foreground">Grade published</p>
            <p className="mt-1 text-4xl font-bold tracking-tight text-foreground">
              {item.marks}
              <span className="text-lg font-medium text-muted-foreground"> / {max}</span>
            </p>
            {item.late && item.penalty ? (
              <p className="mt-1 text-[11px] text-danger">Late penalty applied — adjusted from {item.maxMarks}</p>
            ) : null}
            <div className="mt-4 w-full max-w-md rounded-lg bg-muted/60 p-3 text-left">
              <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Feedback delivered</p>
              <p className="mt-1 text-xs leading-relaxed text-foreground">{item.feedback || "No written feedback."}</p>
            </div>
            <Button variant="outline" size="sm" className="mt-4 h-8 text-xs" onClick={() => setSummaryMode(false)}>
              Reopen for editing
            </Button>
          </div>
        </div>
      ) : (
        /* ---------- grading form ---------- */
        <>
          <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-info-soft text-info">
                <FileText className="h-4.5 w-4.5" size={18} />
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-medium text-foreground">{item.fileName}</p>
                <p className="text-[10px] text-muted-foreground">Submission file · {item.fileName.split(".").pop()?.toUpperCase()} format</p>
              </div>
              <Button
                variant="outline"
                size="sm"
                className="h-7 gap-1 px-2.5 text-xs"
                onClick={() => toast.info("Opening submission", { description: `“${item.fileName}” — document preview opens in the reviewer.` })}
              >
                <ExternalLink className="h-3 w-3" />
                Open submission
              </Button>
            </div>
          </div>

          <div className="grid flex-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
              <Label htmlFor="gp-marks" className="text-xs">
                Marks <span className="font-normal text-muted-foreground">(0 – {max})</span>
              </Label>
              <Input
                id="gp-marks"
                type="number"
                min={0}
                max={max}
                value={marks}
                onChange={(e) => setMarks(e.target.value)}
                placeholder="Enter marks"
                className="mt-1.5 h-9 text-sm"
              />
              {marks !== "" && !marksValid && (
                <p className="mt-1.5 text-[11px] text-danger">Marks must be between 0 and {max}.</p>
              )}
              <div className="mt-3 flex flex-wrap gap-1.5">
                {[0.25, 0.5, 0.75, 1].map((f) => (
                  <button
                    key={f}
                    type="button"
                    onClick={() => setMarks(String(Math.round(max * f)))}
                    className="rounded-md border border-border/70 bg-card px-2 py-1 text-[10px] font-medium text-muted-foreground transition-colors hover:border-brand/50 hover:text-brand"
                  >
                    {Math.round(max * f)}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-col rounded-xl border border-border/70 bg-card p-4 shadow-card">
              <Label htmlFor="gp-feedback" className="text-xs">
                Feedback <span className="font-normal text-muted-foreground">(visible to the student)</span>
              </Label>
              <Textarea
                id="gp-feedback"
                rows={7}
                value={feedback}
                onChange={(e) => setFeedback(e.target.value)}
                placeholder="Explain the rubric outcome and improvements…"
                className="mt-1.5 flex-1 resize-none text-xs"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border/70 bg-card p-3 shadow-card">
            <p className="text-[11px] text-muted-foreground">
              Publishing notifies the student. Late penalties are applied automatically from the course policy.
            </p>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                className="h-8 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90"
                disabled={!marksValid || mutate.isPending}
                onClick={() => mutate.mutate({ approve: true })}
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                Publish grade
              </Button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
