"use client";

// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)

import { Suspense, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  CalendarCheck2,
  CheckCircle2,
  FileText,
  Gauge,
  Hourglass,
  Inbox,
  Plus,
  Timer,
  XCircle,
} from "lucide-react";
import { PageHeader, SectionTitle } from "@/components/common/page-header";
import { StatCard } from "@/components/common/stat-card";
import { EmptyState, StatCardSkeletons } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuth } from "@/contexts/auth-context";
import { api } from "@/lib/api";
import { ExtensionCard } from "@/components/features/extensions/extension-card";
import { InstructorExtensionCard } from "@/components/features/extensions/instructor-extension-card";
import { NewExtensionDialog } from "@/components/features/extensions/new-extension-dialog";
import { ReviewDialog, type ReviewMode } from "@/components/features/extensions/review-dialog";
import type { ExtensionRequest } from "@/types";

// ============================================================
// /extensions — role-based extension workspace.
// Student: own requests + new request dialog.
// Instructor / TA / Coordinator: review queue with decisions.
// ============================================================


function ReviewList({ requests, onReview }: { requests: ExtensionRequest[]; onReview: (request: ExtensionRequest, mode: ReviewMode) => void }) {
  return (
    <ul className="grid gap-4 xl:grid-cols-2">
      {requests.map((req, i) => (
        <InstructorExtensionCard key={req.id} request={req} index={i} onReview={onReview} />
      ))}
    </ul>
  );
}

export default function ExtensionsPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-5">
          <Skeleton className="h-8 w-56" />
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCardSkeletons count={4} />
          </div>
          <Skeleton className="h-40 w-full rounded-xl" />
        </div>
      }
    >
      <ExtensionsInner />
    </Suspense>
  );
}

function ExtensionsInner() {
  const { user } = useAuth();
  const searchParams = useSearchParams();
  const preselected = searchParams.get("assignment");

  const { data: extensions, isLoading } = useQuery({
    queryKey: ["extensions"],
    queryFn: () => api.getExtensions(),
  });

  const { data: assignments } = useQuery({
    queryKey: ["assignments"],
    queryFn: () => api.getAssignments(),
  });

  const isInstructorSide = user ? user.role !== "student" : false;

  return isInstructorSide ? (
    <InstructorView
      extensions={extensions}
      assignmentsCount={assignments?.length ?? 0}
      isLoading={isLoading}
      reviewerName={user?.name ?? "Reviewer"}
    />
  ) : (
    <StudentView
      extensions={extensions}
      assignments={assignments ?? []}
      isLoading={isLoading}
      preselectedAssignmentId={preselected}
      studentId={user?.studentId ?? user?.id ?? ""}
      studentName={user?.name ?? "Student"}
    />
  );
}

// ============================================================
// Student view
// ============================================================

function StudentView({
  extensions, assignments, isLoading, preselectedAssignmentId, studentId, studentName,
}: {
  extensions: ExtensionRequest[] | undefined;
  assignments: Awaited<ReturnType<typeof api.getAssignments>>;
  isLoading: boolean;
  preselectedAssignmentId: string | null;
  studentId: string;
  studentName: string;
}) {
  const [manuallyOpen, setManuallyOpen] = useState(false);
  const [queueTab, setQueueTab] = useState<"all" | "open" | "decided">("all");

  const eligibleCount = useMemo(
    () => assignments.filter((a) => a.status === "pending" || a.status === "overdue").length,
    [assignments],
  );

  // deep-link auto-open derived from state (no effect needed):
  // opening via ?assignment={id} once eligible assignments exist,
  // and stays open until the user dismisses it.
  const [deepLinkDismissed, setDeepLinkDismissed] = useState(false);
  const isDeepLinkOpen = !!preselectedAssignmentId && eligibleCount > 0 && !deepLinkDismissed;
  const dialogOpen = manuallyOpen || isDeepLinkOpen;
  const handleDialogOpenChange = (o: boolean) => {
    setManuallyOpen(o);
    if (!o) setDeepLinkDismissed(true);
  };

  const mine = useMemo(() => {
    const list = (extensions ?? []).filter(
      (e) => e.studentId === studentId || e.studentName === studentName,
    );
    return [...list].sort((a, b) => new Date(b.submittedAt).getTime() - new Date(a.submittedAt).getTime());
  }, [extensions, studentId, studentName]);

  const visible = useMemo(() => {
    if (queueTab === "open") return mine.filter((e) => e.status === "pending" || e.status === "counter_offered");
    if (queueTab === "decided") return mine.filter((e) => e.status === "approved" || e.status === "rejected" || e.status === "withdrawn");
    return mine;
  }, [mine, queueTab]);

  const counts = useMemo(
    () => ({
      total: mine.length,
      pending: mine.filter((e) => e.status === "pending").length,
      approved: mine.filter((e) => e.status === "approved").length,
      rejected: mine.filter((e) => e.status === "rejected").length,
    }),
    [mine],
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title="Extension Requests"
        subtitle={
          extensions
            ? `${counts.total} requests — ${counts.pending} pending, ${counts.approved} approved, ${counts.rejected} rejected`
            : "Loading your requests…"
        }
        actions={
          <Button className="gap-2 bg-brand text-white hover:bg-brand/90" onClick={() => setManuallyOpen(true)}>
            <Plus className="h-4 w-4" />
            New request
          </Button>
        }
      />

      {/* KPI row */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {isLoading || !extensions ? (
          <StatCardSkeletons count={4} />
        ) : (
          <>
            <StatCard label="My requests" value={counts.total} icon={FileText} iconClassName="bg-navy-soft text-foreground" />
            <StatCard label="Pending review" value={counts.pending} icon={Hourglass} iconClassName="bg-warning-soft text-warning" />
            <StatCard label="Approved" value={counts.approved} icon={CheckCircle2} iconClassName="bg-success-soft text-success" />
            <StatCard label="Rejected" value={counts.rejected} icon={XCircle} iconClassName="bg-danger-soft text-danger" />
          </>
        )}
      </div>

      {/* filter tabs */}
      {mine.length > 0 && (
        <Tabs value={queueTab} onValueChange={(v) => setQueueTab(v as typeof queueTab)}>
          <TabsList className="h-9 bg-card p-1">
            <TabsTrigger value="all" className="text-xs">All ({mine.length})</TabsTrigger>
            <TabsTrigger value="open" className="text-xs">Open ({mine.filter((e) => e.status === "pending" || e.status === "counter_offered").length})</TabsTrigger>
            <TabsTrigger value="decided" className="text-xs">Decided ({mine.filter((e) => e.status === "approved" || e.status === "rejected" || e.status === "withdrawn").length})</TabsTrigger>
          </TabsList>
        </Tabs>
      )}

      {/* request cards */}
      {isLoading || !extensions ? (
        <div className="space-y-4">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-44 w-full rounded-xl" />
          ))}
        </div>
      ) : visible.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title={queueTab === "all" ? "No extension requests yet" : "Nothing in this tab"}
          description={
            queueTab === "all"
              ? "If circumstances beyond your control affect a deadline, request an extension with evidence attached."
              : "Switch tabs to see your other requests."
          }
          action={
            queueTab === "all" ? (
              <Button className="gap-2 bg-brand text-white hover:bg-brand/90" onClick={() => setManuallyOpen(true)}>
                <Plus className="h-4 w-4" />
                New request
              </Button>
            ) : undefined
          }
        />
      ) : (
        <ul className="grid gap-4 xl:grid-cols-2">
          {visible.map((req, i) => (
            <ExtensionCard key={req.id} request={req} index={i} canWithdraw />
          ))}
        </ul>
      )}

      <NewExtensionDialog
        open={dialogOpen}
        onOpenChange={handleDialogOpenChange}
        assignments={assignments}
        preselectedAssignmentId={preselectedAssignmentId}
        studentId={studentId}
        studentName={studentName}
      />
    </div>
  );
}

// ============================================================
// Instructor / TA / Coordinator view
// ============================================================

function InstructorView({
  extensions, assignmentsCount, isLoading, reviewerName,
}: {
  extensions: ExtensionRequest[] | undefined;
  assignmentsCount: number;
  isLoading: boolean;
  reviewerName: string;
}) {
  const [reviewState, setReviewState] = useState<{ request: ExtensionRequest; mode: ReviewMode } | null>(null);
  const [queueTab, setQueueTab] = useState<"pending" | "reviewed">("pending");

  const list = extensions ?? [];
  const pending = useMemo(
    () => list.filter((e) => e.status === "pending").sort((a, b) => new Date(a.submittedAt).getTime() - new Date(b.submittedAt).getTime()),
    [list],
  );
  const reviewed = useMemo(
    () =>
      list
        .filter((e) => e.status !== "pending")
        .sort((a, b) => new Date(b.reviewedAt ?? b.submittedAt).getTime() - new Date(a.reviewedAt ?? a.submittedAt).getTime()),
    [list],
  );

  const kpis = useMemo(() => {
    const now = new Date();
    const reviewedAll = list.filter((e) => e.reviewedAt);
    const approvedThisMonth = list.filter((e) => {
      if (e.status !== "approved" || !e.reviewedAt) return false;
      const d = new Date(e.reviewedAt);
      return d.getMonth() === now.getMonth() && d.getFullYear() === now.getFullYear();
    }).length;
    const avgResponseH =
      reviewedAll.length > 0
        ? reviewedAll.reduce((sum, e) => sum + (new Date(e.reviewedAt!).getTime() - new Date(e.submittedAt).getTime()), 0) /
          reviewedAll.length / 3600000
        : null;
    const extensionRate = assignmentsCount > 0 ? Math.round((list.filter((e) => e.status === "approved").length / assignmentsCount) * 100) : 0;
    return { approvedThisMonth, avgResponseH, extensionRate };
  }, [list, assignmentsCount]);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Extension Requests"
        subtitle={`${pending.length} awaiting review · ${reviewed.length} decided this semester`}
      />

      {/* KPI row */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {isLoading || !extensions ? (
          <StatCardSkeletons count={4} />
        ) : (
          <>
            <StatCard label="Pending review" value={pending.length} icon={Hourglass} iconClassName="bg-warning-soft text-warning" />
            <StatCard label="Approved this month" value={kpis.approvedThisMonth} icon={CalendarCheck2} iconClassName="bg-success-soft text-success" />
            <StatCard
              label="Avg response time"
              value={kpis.avgResponseH !== null ? `${kpis.avgResponseH.toFixed(1)}h` : "—"}
              icon={Timer}
              iconClassName="bg-info-soft text-info"
            />
            <StatCard
              label="Extension rate"
              value={`${kpis.extensionRate}%`}
              icon={Gauge}
              iconClassName="bg-purple-soft text-purple"
              footer={<span className="text-[11px] text-muted-foreground">of {assignmentsCount} assignments</span>}
            />
          </>
        )}
      </div>

      {/* queue tabs */}
      <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }}>
        <Tabs value={queueTab} onValueChange={(v) => setQueueTab(v as typeof queueTab)}>
          <TabsList className="h-9 bg-card p-1">
            <TabsTrigger value="pending" className="text-xs">
              Pending queue ({pending.length})
            </TabsTrigger>
            <TabsTrigger value="reviewed" className="text-xs">
              Recently reviewed ({reviewed.length})
            </TabsTrigger>
          </TabsList>
        </Tabs>
      </motion.div>

      {queueTab === "pending" ? (
        isLoading || !extensions ? (
          <div className="space-y-4">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-52 w-full rounded-xl" />
            ))}
          </div>
        ) : pending.length === 0 ? (
          <EmptyState
            icon={CheckCircle2}
            title="Queue is clear"
            description="No pending extension requests right now. New requests from students will appear here."
          />
        ) : (
          <ReviewList requests={pending} onReview={(request, mode) => setReviewState({ request, mode })} />
        )
      ) : isLoading || !extensions ? (
        <Skeleton className="h-40 w-full rounded-xl" />
      ) : reviewed.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title="Nothing reviewed yet"
          description="Approved, rejected and counter-offered requests will be archived here."
        />
      ) : (
        <section aria-label="Reviewed requests">
          <SectionTitle title="Recently reviewed" subtitle="Decisions made on extension requests" />
          <ReviewList requests={reviewed} onReview={(request, mode) => setReviewState({ request, mode })} />
        </section>
      )}

      {/* decision dialogs */}
      {reviewState && (
        <ReviewDialog
          key={`${reviewState.request.id}-${reviewState.mode}`}
          request={reviewState.request}
          mode={reviewState.mode}
          reviewerName={reviewerName}
          open
          onOpenChange={(o) => !o && setReviewState(null)}
        />
      )}
    </div>
  );
}
