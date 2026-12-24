"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, FileClock } from "lucide-react";
import { SectionTitle } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useCapabilities } from "@/hooks/use-capabilities";
import { AdviseExtensionDialog } from "@/components/features/extensions/advise-dialog";

// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2), Academic Advisor actor.
/** Right rail — extension requests awaiting advisor-visible review (escalations). */
export function ExtensionEscalations() {
  // Caseload-scoped feed (advisees.access) — NOT the raw /extensions list.
  const extensionsQ = useQuery({ queryKey: ["advisee-extensions"], queryFn: () => api.getAdviseeExtensions() });
  // Links into the full review queue only for roles that may open it
  // (middleware bounces /extensions for roles without extensions.access).
  const { can } = useCapabilities();
  const canOpenQueue = can("extensions.access");
  const canAdvise = can("extensions.advise"); // F7: advisor adds a recorded review

  const escalations = (extensionsQ.data ?? []).filter((e) => e.status === "pending");

  const daysPending = (submittedAt: string) => Math.floor((Date.now() - new Date(submittedAt).getTime()) / 86400000);

  return (
    <div>
      <SectionTitle
        title="Extension escalations"
        description="Pending requests older than the standard review window"
        actions={
          canOpenQueue ? (
            <Link href="/extensions" className="text-[11px] font-medium text-brand underline-offset-2 hover:underline">
              Open queue
            </Link>
          ) : undefined
        }
      />
      <div className="space-y-2.5">
        {extensionsQ.isLoading ? (
          <>
            <Skeleton className="h-24 rounded-lg" />
            <Skeleton className="h-24 rounded-lg" />
          </>
        ) : escalations.length === 0 ? (
          <p className="rounded-xl border border-dashed border-border bg-card/50 px-4 py-6 text-center text-xs text-muted-foreground">
            No extension escalations — the review queue is clear.
          </p>
        ) : (
          escalations.map((ext) => {
            const days = daysPending(ext.submittedAt);
            return (
              <div key={ext.id} className="rounded-lg border border-purple/30 bg-purple-soft/40 p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-start gap-2.5">
                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-purple-soft text-purple">
                      <FileClock className="h-4 w-4" />
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-[13px] font-semibold text-foreground">{ext.studentName}</p>
                      <p className="truncate text-[11px] text-muted-foreground">
                        {ext.assignmentTitle} · {ext.courseCode}
                      </p>
                    </div>
                  </div>
                  <StatusBadge tone="purple">{days <= 0 ? "Today" : `${days}d pending`}</StatusBadge>
                </div>
                <div className="mt-2.5 flex items-center justify-between gap-2">
                  <span className="truncate text-[10px] text-muted-foreground">{ext.reason}</span>
                  {canAdvise && <AdviseExtensionDialog request={ext} queryKey={["advisee-extensions"]} />}
                  {canOpenQueue && (
                    <Link
                      href="/extensions"
                      className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md border border-purple/30 bg-card px-2.5 text-[11px] font-medium text-purple transition-colors hover:bg-purple-soft"
                    >
                      Review <ArrowUpRight className="h-3 w-3" />
                    </Link>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
