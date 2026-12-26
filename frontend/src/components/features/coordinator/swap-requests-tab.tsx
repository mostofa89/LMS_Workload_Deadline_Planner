"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeftRight, ArrowRight, CheckCircle2, TriangleAlert, XCircle } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge } from "@/components/common/badges";
import { EmptyState } from "@/components/common/states";
import { SectionTitle } from "@/components/common/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Course, DeadlineSwapRequest } from "@/types";
import { fmtDate, initialsOf, timeAgo } from "@/components/features/instructor/instructor-shared";

const STATUS_FILTERS = [
  { value: "all", label: "All statuses" },
  { value: "pending", label: "Pending" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
] as const;

type StatusFilter = (typeof STATUS_FILTERS)[number]["value"];

function SwapStatusBadge({ status }: { status: DeadlineSwapRequest["status"] }) {
  if (status === "approved") return <StatusBadge tone="success">Approved</StatusBadge>;
  if (status === "rejected") return <StatusBadge tone="danger">Rejected</StatusBadge>;
  return <StatusBadge tone="warning">Pending review</StatusBadge>;
}

export function SwapRequestsTab() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<StatusFilter>("all");

  const swapsQ = useQuery({ queryKey: ["deadline-swaps"], queryFn: () => api.getDeadlineSwaps() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  const reviewMutation = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approved" | "rejected" }) => api.reviewSwap(id, decision),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["deadline-swaps"] });
      if (updated) {
        toast.success(`Swap ${updated.status}`, {
          description: `${updated.courseCode} · ${updated.instructor} — instructor has been notified of the decision.`,
        });
      }
    },
    onError: () => toast.error("Could not record the decision. Please try again."),
  });

  const courseMap = useMemo(() => new Map((coursesQ.data ?? []).map((c: Course) => [c.id, c])), [coursesQ.data]);
  const swaps = swapsQ.data ?? [];
  const filtered = filter === "all" ? swaps : swaps.filter((s) => s.status === filter);
  const counts = {
    pending: swaps.filter((s) => s.status === "pending").length,
    approved: swaps.filter((s) => s.status === "approved").length,
    rejected: swaps.filter((s) => s.status === "rejected").length,
  };

  return (
    <div className="space-y-4">
      <SectionTitle
        title="Deadline swap requests"
        description="Instructor requests to move assessment deadlines — coordination decisions are logged to the audit trail"
        actions={
          <Select value={filter} onValueChange={(v) => setFilter(v as StatusFilter)}>
            <SelectTrigger className="h-8 w-[160px] bg-card text-xs">
              <SelectValue placeholder="Filter by status" />
            </SelectTrigger>
            <SelectContent>
              {STATUS_FILTERS.map((f) => (
                <SelectItem key={f.value} value={f.value} className="text-xs">
                  {f.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
      />

      {/* Summary strip */}
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge tone="warning">{counts.pending} pending</StatusBadge>
        <StatusBadge tone="success">{counts.approved} approved</StatusBadge>
        <StatusBadge tone="danger">{counts.rejected} rejected</StatusBadge>
        <span className="text-[11px] text-muted-foreground">Decisions are final and notify the requesting instructor.</span>
      </div>

      {swapsQ.isLoading || coursesQ.isLoading ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-48 rounded-xl" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={ArrowLeftRight}
          title="No swap requests here"
          description={`No requests match the "${filter}" filter. Instructors submit swap requests from their planner when deadlines collide.`}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {filtered.map((swap) => {
            const course = courseMap.get(swap.courseId);
            const color = course?.color ?? "#1A56DB";
            const isPending = swap.status === "pending";
            return (
              <div key={swap.id} className="flex flex-col rounded-xl border border-border/70 bg-card p-4 shadow-card transition-shadow hover:shadow-card-hover">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-soft text-xs font-semibold text-brand">
                      {initialsOf(swap.instructor)}
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-[13px] font-semibold text-foreground">{swap.instructor}</p>
                      <p className="text-[10px] text-muted-foreground">Requested {timeAgo(swap.at)}</p>
                    </div>
                  </div>
                  <SwapStatusBadge status={swap.status} />
                </div>

                {/* Course chip */}
                <div className="mt-3">
                  <span
                    className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold"
                    style={{ background: `${color}14`, color }}
                  >
                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: color }} />
                    {swap.courseCode} · {course?.name ?? "Course"}
                  </span>
                </div>

                {/* Current → requested */}
                <div className="mt-3 flex items-center gap-3 rounded-lg bg-muted/50 px-3 py-2.5">
                  <div className="text-center">
                    <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">Current</p>
                    <p className="text-[13px] font-semibold text-foreground">{fmtDate(swap.currentDeadline)}</p>
                  </div>
                  <ArrowRight className="h-4 w-4 shrink-0 text-brand" />
                  <div className="text-center">
                    <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">Requested</p>
                    <p className="text-[13px] font-semibold text-brand">{fmtDate(swap.requestedDeadline)}</p>
                  </div>
                  <span className="ml-auto text-[10px] text-muted-foreground">
                    {Math.round((new Date(swap.requestedDeadline).getTime() - new Date(swap.currentDeadline).getTime()) / 86400000) > 0 ? "+" : ""}
                    {Math.round((new Date(swap.requestedDeadline).getTime() - new Date(swap.currentDeadline).getTime()) / 86400000)}d shift
                  </span>
                </div>

                <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
                  <span className="font-medium text-foreground">Reason · </span>
                  {swap.reason}
                </p>

                {swap.conflictsWith && swap.conflictsWith.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {swap.conflictsWith.map((conflict) => (
                      <StatusBadge key={conflict} tone="danger">
                        <TriangleAlert className="h-3 w-3" /> {conflict}
                      </StatusBadge>
                    ))}
                  </div>
                )}

                {isPending && (
                  <div className="mt-4 flex items-center gap-2 border-t border-border/60 pt-3">
                    <Button
                      size="sm"
                      className="h-8 flex-1 gap-1.5 bg-brand text-white hover:bg-brand/90"
                      disabled={reviewMutation.isPending}
                      onClick={() => reviewMutation.mutate({ id: swap.id, decision: "approved" })}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-8 flex-1 gap-1.5 border-danger/30 bg-card text-danger hover:bg-danger-soft hover:text-danger"
                      disabled={reviewMutation.isPending}
                      onClick={() => reviewMutation.mutate({ id: swap.id, decision: "rejected" })}
                    >
                      <XCircle className="h-3.5 w-3.5" /> Reject
                    </Button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <p className="text-[11px] text-muted-foreground">
        Approved swaps propagate to student planners automatically. Need the full history?{" "}
        <Link href="/reports" className="font-medium text-brand underline-offset-2 hover:underline">
          Open coordination reports
        </Link>
      </p>
    </div>
  );
}
