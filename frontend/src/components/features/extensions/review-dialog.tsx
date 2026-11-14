"use client";

// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Ban, CheckCircle2, Split } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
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
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";
import { formatDateTime } from "@/components/features/assignments/shared";
import type { ExtensionRequest } from "@/types";

// ============================================================
// ReviewDialog (instructor / TA / coordinator) — one dialog with
// three modes: approve (deadline + penalty waiver + comment),
// reject (required comment), counter-offer (proposed date + comment).
// ============================================================

export type ReviewMode = "approved" | "rejected" | "counter_offered";

const MODE_META: Record<
  ReviewMode,
  { title: string; description: string; cta: string; icon: typeof CheckCircle2; buttonClass: string }
> = {
  approved: {
    title: "Approve extension",
    description: "Confirm the new deadline. Students see it displayed separately from the original class deadline.",
    cta: "Approve request",
    icon: CheckCircle2,
    buttonClass: "bg-brand text-white hover:bg-brand/90",
  },
  rejected: {
    title: "Reject extension",
    description: "A short comment is required — the student will see it on their request.",
    cta: "Reject request",
    icon: Ban,
    buttonClass: "bg-danger text-white hover:bg-red-600",
  },
  counter_offered: {
    title: "Counter-offer",
    description: "Propose a different arrangement — e.g. split submission or a shorter extension.",
    cta: "Send counter-offer",
    icon: Split,
    buttonClass: "bg-purple text-white hover:bg-violet-600",
  },
};

export function ReviewDialog({
  request, mode, reviewerName, open, onOpenChange,
}: {
  request: ExtensionRequest;
  mode: ReviewMode;
  reviewerName: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const meta = MODE_META[mode];

  // initial state computed at mount — the dialog remounts per open,
  // so defaults (requested deadline as the confirmed date, etc.) reset.
  const base = mode === "counter_offered" ? request.originalDeadline : request.requestedDeadline;
  const [date, setDate] = useState(() => new Date(base).toISOString().slice(0, 10));
  const [comment, setComment] = useState("");
  const [error, setError] = useState<string | null>(null);

  const reviewMutation = useMutation({
    mutationFn: () =>
      api.reviewExtension(
        request.id,
        mode,
        comment.trim(),
        mode === "rejected" ? undefined : new Date(`${date}T23:59:00`).toISOString(),
      ),
    onSuccess: (req) => {
      const verb = mode === "approved" ? "approved" : mode === "rejected" ? "rejected" : "counter-offered";
      toast.success(`Request ${verb}`, { description: `“${req?.assignmentTitle}” — ${req?.studentName} has been notified.` });
      queryClient.invalidateQueries({ queryKey: ["extensions"] });
      queryClient.invalidateQueries({ queryKey: ["assignments"] });
      onOpenChange(false);
    },
    onError: (e) => toast.error("Review failed", { description: errorMessage(e) }),
  });

  const handleSubmit = () => {
    if (mode !== "rejected") {
      if (!date) {
        setError("Choose a deadline date.");
        return;
      }
      if (new Date(`${date}T23:59:00`).getTime() <= new Date(request.originalDeadline).getTime()) {
        setError("The new deadline must fall after the original class deadline.");
        return;
      }
    }
    if (comment.trim().length < 5) {
      setError(mode === "approved" ? "Add a brief comment (min 5 characters) for the record." : "A comment is required (min 5 characters).");
      return;
    }
    setError(null);
    reviewMutation.mutate();
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto scroll-slim sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-base">
            <meta.icon className={`h-4 w-4 ${mode === "approved" ? "text-brand" : mode === "rejected" ? "text-danger" : "text-purple"}`} />
            {meta.title}
          </DialogTitle>
          <DialogDescription>{meta.description}</DialogDescription>
        </DialogHeader>

        {/* request summary */}
        <div className="rounded-lg border border-border/70 bg-muted/40 p-3 text-xs">
          <p className="font-semibold text-foreground">{request.assignmentTitle}</p>
          <p className="mt-0.5 text-muted-foreground">
            {request.courseCode} · {request.studentName} ({request.studentId})
          </p>
          <p className="mt-1.5 text-foreground/80">
            {formatDateTime(request.originalDeadline)} → {formatDateTime(request.requestedDeadline)}
          </p>
          <p className="mt-1.5 line-clamp-2 text-[11px] italic text-muted-foreground">“{request.reason}”</p>
        </div>

        <div className="space-y-3.5 py-1">
          {mode !== "rejected" && (
            <div className="space-y-1.5">
              <Label htmlFor="review-date">
                {mode === "approved" ? "Confirmed new deadline" : "Proposed new deadline"}
              </Label>
              <Input
                id="review-date"
                type="date"
                value={date}
                onChange={(e) => { setDate(e.target.value); setError(null); }}
                className="bg-card"
              />
            </div>
          )}

          <div className="space-y-1.5">
            <Label htmlFor="review-comment">
              Comment {mode !== "approved" && <span className="text-danger">*</span>}
              {mode === "approved" && <span className="text-muted-foreground">(optional)</span>}
            </Label>
            <Textarea
              id="review-comment"
              value={comment}
              onChange={(e) => { setComment(e.target.value); setError(null); }}
              rows={3}
              placeholder={
                mode === "approved"
                  ? "e.g. Approved — 48h extension granted, keep the scope unchanged."
                  : mode === "rejected"
                    ? "Required — explain why the extension is denied and any next steps."
                    : "Explain the counter-offer — e.g. submit a portion on time, remainder later."
              }
              aria-invalid={!!error}
            />
          </div>

          {error && (
            <p className="text-[11px] font-medium text-danger" role="alert">{error}</p>
          )}
        </div>

        <DialogFooter className="gap-2">
          <Button variant="outline" className="bg-card" onClick={() => onOpenChange(false)} disabled={reviewMutation.isPending}>
            Cancel
          </Button>
          <Button className={meta.buttonClass} onClick={handleSubmit} disabled={reviewMutation.isPending}>
            {reviewMutation.isPending ? (
              <>
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" aria-hidden />
                Saving…
              </>
            ) : (
              meta.cta
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
