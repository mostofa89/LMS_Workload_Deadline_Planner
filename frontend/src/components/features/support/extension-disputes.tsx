"use client";

// Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { FileWarning } from "lucide-react";
import { SectionTitle } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useCapabilities } from "@/hooks/use-capabilities";
import { AdviseExtensionDialog } from "@/components/features/extensions/advise-dialog";

// ============================================================
// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2), Help Desk actor.
// Disputed extension decisions in the institution; the Help Desk adds a recorded review
// (e.g. what the student told the desk). Deciding stays with instructors/coordinators.
// ============================================================

export function ExtensionDisputes() {
  const { can, role } = useCapabilities();
  // Advisors may review extensions too, but the list of disputes is for the help desk.
  const enabled = can("extensions.advise") && role !== "advisor";
  const q = useQuery({ queryKey: ["support-disputes"], queryFn: () => api.getSupportDisputes(), enabled });
  if (!enabled) return null;
  const rows = q.data ?? [];
  return (
    <div className="space-y-3">
      <SectionTitle title="Disputed extension decisions" description="Add context for the staff who decide; you can't approve or reject" />
      {q.isLoading ? (
        <Skeleton className="h-20 rounded-lg" />
      ) : rows.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border bg-card/50 px-4 py-6 text-center text-xs text-muted-foreground">
          No disputed extension decisions.
        </p>
      ) : (
        <div className="space-y-2">
          {rows.map((r) => (
            <div key={r.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-border/70 bg-card p-3">
              <FileWarning className="h-4 w-4 shrink-0 text-warning" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-[13px] font-semibold text-foreground">{r.studentName}</p>
                <p className="truncate text-[11px] text-muted-foreground">{r.assignmentTitle} · {r.courseCode}</p>
              </div>
              <StatusBadge tone="warning">{r.status}</StatusBadge>
              <AdviseExtensionDialog request={r} queryKey={["support-disputes"]} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
