"use client";

// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)

import { Ban, CheckCircle2, Split } from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { formatDateTime, formatRelative } from "@/components/features/assignments/shared";
import { ExtensionHistoryTimeline, ExtensionStatusBadge, DeadlineChange, ExpandableReason, SupportingDocumentChip, ExtensionCardShell } from "./shared";
import type { ReviewMode } from "./review-dialog";
import type { ExtensionRequest } from "@/types";
import { initialsOf } from "@/components/features/instructor/instructor-shared";

// ============================================================
// InstructorExtensionCard — review queue card with student
// info, request details, timeline and decision actions.
// ============================================================

export function InstructorExtensionCard({
  request, index = 0, onReview,
}: {
  request: ExtensionRequest;
  index?: number;
  onReview: (request: ExtensionRequest, mode: ReviewMode) => void;
}) {
  const initials = initialsOf(request.studentName);

  const reviewerComment = request.comments[request.comments.length - 1];

  return (
    <ExtensionCardShell index={index}>
      {/* student + assignment header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <Avatar className="h-9 w-9 border border-border/70">
            <AvatarFallback className="bg-brand-soft text-[11px] font-semibold text-brand">{initials}</AvatarFallback>
          </Avatar>
          <div className="min-w-0">
            <p className="text-sm font-semibold text-foreground">{request.studentName}</p>
            <p className="text-[11px] font-mono text-muted-foreground">{request.studentId}</p>
          </div>
        </div>
        <div className="flex flex-col items-end gap-1.5">
          <ExtensionStatusBadge status={request.status} />
          <p className="text-[10px] text-muted-foreground">Requested {formatRelative(request.submittedAt)}</p>
        </div>
      </div>

      {/* assignment info */}
      <div className="mt-3 rounded-lg border border-border/70 bg-muted/30 px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center rounded-full bg-brand-soft px-2 py-0.5 text-[10px] font-semibold text-brand">
            {request.courseCode}
          </span>
          <p className="text-xs font-semibold text-foreground">{request.assignmentTitle}</p>
        </div>
        <DeadlineChange request={request} className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px]" />
      </div>

      {/* reason */}
      <ExpandableReason reason={request.reason} clampClass="line-clamp-3" threshold={160} />

      {/* supporting document */}
      <SupportingDocumentChip request={request} />

      {/* outcome (reviewed requests) */}
      {request.status === "approved" && request.approvedDeadline && (
        <div className="mt-3 rounded-lg border border-success/30 bg-success-soft p-2.5">
          <p className="flex items-center gap-1.5 text-[11px] font-semibold text-success">
            <CheckCircle2 className="h-3.5 w-3.5" />
            Approved — new deadline {formatDateTime(request.approvedDeadline)}
          </p>
          {reviewerComment && <p className="mt-1 text-[11px] text-foreground/80">“{reviewerComment.text}”</p>}
        </div>
      )}
      {request.status === "rejected" && reviewerComment && (
        <div className="mt-3 rounded-lg border border-danger/30 bg-danger-soft p-2.5">
          <p className="text-[11px] font-semibold text-danger">Rejected</p>
          <p className="mt-1 text-[11px] text-foreground/80">“{reviewerComment.text}”</p>
        </div>
      )}
      {request.status === "counter_offered" && (
        <div className="mt-3 rounded-lg border border-purple/30 bg-purple-soft p-2.5">
          <p className="flex items-center gap-1.5 text-[11px] font-semibold text-purple">
            <Split className="h-3.5 w-3.5" />
            Counter-offer{request.approvedDeadline ? ` — ${formatDateTime(request.approvedDeadline)}` : ""}
          </p>
          {reviewerComment && <p className="mt-1 text-[11px] text-foreground/80">“{reviewerComment.text}”</p>}
        </div>
      )}

      {/* history */}
      <div className="mt-3 border-t border-border/60 pt-2.5">
        <ExtensionHistoryTimeline history={request.history} />
      </div>

      {/* decision actions — only for pending requests */}
      {request.status === "pending" && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button
            size="sm"
            className="h-8 gap-1.5 bg-brand text-white hover:bg-brand/90"
            onClick={() => onReview(request, "approved")}
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            Approve
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-8 gap-1.5 border-danger/40 bg-card text-danger hover:bg-danger-soft hover:text-danger"
            onClick={() => onReview(request, "rejected")}
          >
            <Ban className="h-3.5 w-3.5" />
            Reject
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-8 gap-1.5 border-purple/40 bg-card text-purple hover:bg-purple-soft hover:text-purple"
            onClick={() => onReview(request, "counter_offered")}
          >
            <Split className="h-3.5 w-3.5" />
            Counter-offer
          </Button>
        </div>
      )}
    </ExtensionCardShell>
  );
}
