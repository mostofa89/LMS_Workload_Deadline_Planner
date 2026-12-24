"use client";

// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Check, FileText, Hourglass, X } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { initialsOf, timeAgo } from "./instructor-shared";

// ============================================================
// Extension requests — quick approve / reject for pending asks
// ============================================================

export function ExtensionRequestsCard() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [decided, setDecided] = useState<Record<string, "approved" | "rejected">>({});

  const extensionsQ = useQuery({ queryKey: ["extensions"], queryFn: () => api.getExtensions() });

  const review = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approved" | "rejected" }) =>
      api.reviewExtension(id, decision, decision === "approved"
        ? "Approved from the instructor dashboard quick actions."
        : "Rejected from the instructor dashboard quick actions."),
    onSuccess: (rec, vars) => {
      toast[vars.decision === "approved" ? "success" : "info"](
        vars.decision === "approved" ? "Extension approved" : "Extension rejected",
        { description: `${rec?.studentName ?? "Student"} · ${rec?.assignmentTitle ?? "assignment"}` },
      );
      setDecided((d) => ({ ...d, [vars.id]: vars.decision }));
      queryClient.invalidateQueries({ queryKey: ["extensions"] });
    },
    onError: () => toast.error("Could not record the decision — please retry."),
  });

  if (extensionsQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 2 }).map((_, i) => (
          <div key={i} className="rounded-lg border border-border/70 p-3">
            <Skeleton className="h-3 w-28" />
            <Skeleton className="mt-2 h-3 w-3/4" />
            <Skeleton className="mt-3 h-7 w-32" />
          </div>
        ))}
      </div>
    );
  }

  const pending = (extensionsQ.data ?? []).filter((e) => e.status === "pending");

  if (pending.length === 0) {
    return (
      <EmptyState
        icon={Hourglass}
        title="No pending requests"
        description="All extension requests have been reviewed. New requests from students will appear here."
        className="py-8"
      />
    );
  }

  return (
    <div className="space-y-3">
      {pending.map((ext) => {
        const local = decided[ext.id];
        const extraDays = Math.max(
          0,
          Math.round((new Date(ext.requestedDeadline).getTime() - new Date(ext.originalDeadline).getTime()) / 86400000),
        );
        return (
          <div key={ext.id} className="rounded-lg border border-border/70 bg-card p-3 shadow-card">
            <div className="flex items-start gap-2.5">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-info-soft text-[11px] font-semibold text-info">
                {initialsOf(ext.studentName)}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <p className="text-[13px] font-medium text-foreground">{ext.studentName}</p>
                  <span className="rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">{ext.courseCode}</span>
                  <span className="text-[11px] text-muted-foreground">· {timeAgo(ext.submittedAt)}</span>
                </div>
                <p className="truncate text-[11px] text-muted-foreground">{ext.assignmentTitle}</p>
                <p className="mt-1.5 line-clamp-2 text-[11px] leading-relaxed text-muted-foreground">“{ext.reason}”</p>
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground">
                  <span className="rounded-md bg-info-soft px-1.5 py-0.5 font-medium text-info">+{extraDays}d requested</span>
                  {ext.supportingDocument && (
                    <span className="inline-flex items-center gap-1 rounded-md bg-muted px-1.5 py-0.5">
                      <FileText className="h-3 w-3" />
                      {ext.supportingDocument.name}
                    </span>
                  )}
                </div>
              </div>
            </div>
            <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border/60 pt-2.5">
              {local ? (
                <StatusBadge tone={local === "approved" ? "success" : "neutral"}>
                  {local === "approved" ? "Approved" : "Rejected"} · recorded
                </StatusBadge>
              ) : (
                <span className="inline-flex items-center gap-1 text-[10px] text-muted-foreground">
                  <Hourglass className="h-3 w-3" />
                  {ext.originalDeadline ? `original ${new Date(ext.originalDeadline).toLocaleDateString("en-US", { month: "short", day: "numeric" })}` : ""}
                </span>
              )}
              <div className="flex items-center gap-1.5">
                <Button
                  size="sm"
                  variant="outline"
                  className="h-7 gap-1 px-2.5 text-xs"
                  disabled={review.isPending}
                  onClick={() => review.mutate({ id: ext.id, decision: "rejected" })}
                >
                  <X className="h-3 w-3" />
                  Reject
                </Button>
                <Button
                  size="sm"
                  className="h-7 gap-1 bg-brand px-2.5 text-xs text-white hover:bg-brand/90"
                  disabled={review.isPending}
                  onClick={() => review.mutate({ id: ext.id, decision: "approved" })}
                >
                  <Check className="h-3 w-3" />
                  Approve
                </Button>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
