"use client";

// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)

import { Ban, CheckCircle2, Split } from "lucide-react";
import { toast } from "sonner";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { formatDateTime, formatRelative } from "@/components/features/assignments/shared";
import { ExtensionHistoryTimeline, ExtensionStatusBadge, DeadlineChange, ExpandableReason, SupportingDocumentChip, ExtensionCardShell } from "./shared";
import type { ExtensionRequest } from "@/types";

// ============================================================
// ExtensionCard (student view) — own request with reason,
// status outcome boxes, doc chip, history and withdraw action.
// ============================================================

export function ExtensionCard({
  request, index = 0, canWithdraw = false,
}: {
  request: ExtensionRequest;
  index?: number;
  canWithdraw?: boolean;
}) {
  const queryClient = useQueryClient();

  const withdrawMutation = useMutation({
    mutationFn: () => api.withdrawExtension(request.id),
    onSuccess: () => {
      toast.success("Request withdrawn", { description: `Your extension request for “${request.assignmentTitle}” was withdrawn.` });
      queryClient.invalidateQueries({ queryKey: ["extensions"] });
    },
    onError: () => toast.error("Could not withdraw", { description: "Please try again in a moment." }),
  });

  const reviewerComment = request.comments[request.comments.length - 1];

  return (
    <ExtensionCardShell index={index}>
      {/* header */}
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center rounded-full bg-brand-soft px-2 py-0.5 text-[10px] font-semibold text-brand">
              {request.courseCode}
            </span>
            <h3 className="truncate text-sm font-semibold text-foreground">{request.assignmentTitle}</h3>
          </div>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            Submitted {formatRelative(request.submittedAt)}
            {request.reviewedBy ? ` · reviewed by ${request.reviewedBy}` : ""}
          </p>
        </div>
        <ExtensionStatusBadge status={request.status} />
      </div>

      {/* deadline transition */}
      <DeadlineChange request={request} className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-border/70 bg-muted/30 px-3 py-2 text-xs" />

      {/* reason — 2-line clamp with expand */}
      <ExpandableReason reason={request.reason} clampClass="line-clamp-2" threshold={120} chevrons />

      {/* supporting document chip */}
      <SupportingDocumentChip request={request} />

      {/* outcome boxes — approved displayed separately from the original class deadline */}
      {request.status === "approved" && request.approvedDeadline && (
        <div className="mt-3 rounded-lg border border-success/30 bg-success-soft p-3" role="status">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-success">
            <CheckCircle2 className="h-4 w-4" />
            Approved — new deadline {formatDateTime(request.approvedDeadline)}
          </p>
          <p className="mt-1 text-[11px] text-foreground/80">
            This extension deadline replaces, and is separate from, the original class deadline of{" "}
            <span className="font-medium">{formatDateTime(request.originalDeadline)}</span>.
            {request.penaltyWaived ? " Late penalty waived." : ""}
          </p>
        </div>
      )}

      {request.status === "counter_offered" && (
        <div className="mt-3 rounded-lg border border-purple/30 bg-purple-soft p-3" role="status">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-purple">
            <Split className="h-4 w-4" />
            Counter-offer{request.approvedDeadline ? ` — proposed deadline ${formatDateTime(request.approvedDeadline)}` : ""}
          </p>
          {reviewerComment && <p className="mt-1 text-[11px] leading-relaxed text-foreground/80">“{reviewerComment.text}”</p>}
        </div>
      )}

      {request.status === "rejected" && (
        <div className="mt-3 rounded-lg border border-danger/30 bg-danger-soft p-3" role="status">
          <p className="text-xs font-semibold text-danger">Request rejected</p>
          {reviewerComment && (
            <p className="mt-1 text-[11px] leading-relaxed text-foreground/80">
              “{reviewerComment.text}” — {request.reviewedBy}
            </p>
          )}
        </div>
      )}

      {/* history + withdraw */}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5">
        <ExtensionHistoryTimeline history={request.history} />
        {canWithdraw && request.status === "pending" && (
          <Button
            variant="outline"
            size="sm"
            className="h-7 gap-1.5 border-danger/40 bg-card px-2 text-[11px] text-danger hover:bg-danger-soft hover:text-danger"
            onClick={() => withdrawMutation.mutate()}
            disabled={withdrawMutation.isPending}
          >
            <Ban className="h-3.5 w-3.5" />
            {withdrawMutation.isPending ? "Withdrawing…" : "Withdraw"}
          </Button>
        )}
      </div>
    </ExtensionCardShell>
  );
}
