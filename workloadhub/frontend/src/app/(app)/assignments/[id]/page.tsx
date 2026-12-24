"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
// Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  CalendarClock,
  CalendarDays,
  ChevronLeft,
  Clock,
  Download,
  FileText,
  Gauge,
  Hourglass,
  ListOrdered,
  MessageSquareQuote,
  Paperclip,
  Target,
} from "lucide-react";
import { toast } from "sonner";
import { SectionTitle } from "@/components/common/page-header";
import { PriorityBadge, StatusBadge } from "@/components/common/badges";
import { ProgressRing } from "@/components/common/progress-ring";
import { EmptyState, StatCardSkeleton } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage } from "@/lib/api";
import { AssignmentStatusBadge, DifficultyBadge, assignmentTypeMeta, formatDate, formatDateTime, formatRelative, CardSection, useAssignment } from "@/components/features/assignments/shared";
import { SubmissionHistory } from "@/components/features/assignments/submission-history";
import { MyEstimateCard, ProjectMilestones } from "@/components/features/assignments/my-estimate-card";
import type { Assignment } from "@/types";

// ============================================================
// /assignments/[id] — assignment detail with meta rail,
// status-driven CTA, extension callout and submission history.
// ============================================================

export default function AssignmentDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [scrolledToHistory, setScrolledToHistory] = useState(false);

  const { assignment, isLoading, submissions, subsLoading } = useAssignment(id);

  const { data: extensions } = useQuery({
    queryKey: ["extensions"],
    queryFn: () => api.getExtensions(),
  });

  const { data: courses } = useQuery({
    queryKey: ["courses"],
    queryFn: () => api.getCourses(),
  });

  // Approved / counter-offered extension may set a new effective deadline
  // (assignment.extendedDeadline takes precedence when present).
  const extendedDeadline = useMemo(() => {
    if (!assignment) return undefined;
    const ext = extensions?.find(
      (e) =>
        e.assignmentId === assignment.id &&
        (e.status === "approved" || e.status === "counter_offered") &&
        e.approvedDeadline,
    );
    return assignment.extendedDeadline ?? ext?.approvedDeadline;
  }, [assignment, extensions]);

  const assignmentSubmissions = useMemo(
    () => (submissions ?? []).filter((s) => s.assignmentId === id),
    [submissions, id],
  );

  const instructor = courses?.find((c) => c.id === assignment?.courseId)?.instructor;

  const scrollToHistory = () => {
    document.getElementById("submission-history")?.scrollIntoView({ behavior: "smooth", block: "start" });
    setScrolledToHistory(true);
  };

  if (isLoading) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-8 w-64" />
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-4 lg:col-span-2">
            <StatCardSkeleton />
            <StatCardSkeleton />
          </div>
          <StatCardSkeleton />
        </div>
      </div>
    );
  }

  if (!assignment) {
    return (
      <EmptyState
        icon={FileText}
        title="Assignment not found"
        description="This assignment may have been unpublished or the link is incorrect."
        action={
          <Button asChild variant="outline" className="bg-card">
            <Link href="/assignments">Back to assignments</Link>
          </Button>
        }
      />
    );
  }

  const type = assignmentTypeMeta(assignment.type);
  const TypeIcon = type.icon;

  return (
    <div className="space-y-5">
      <Button asChild variant="ghost" size="sm" className="-ml-2 text-muted-foreground">
        <Link href="/assignments">
          <ChevronLeft className="h-4 w-4" />
          All assignments
        </Link>
      </Button>

      {/* ---------- Header card ---------- */}
      <motion.section
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3, ease: "easeOut" }}
        className="overflow-hidden rounded-xl border border-border/70 bg-card shadow-card"
        aria-label="Assignment overview"
      >
        <div className="h-1.5 w-full" style={{ backgroundColor: assignment.courseColor }} />
        <div className="p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-brand-soft text-brand">
                <TypeIcon className="h-5 w-5" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge tone="brand" dot={false}>{type.label}</StatusBadge>
                  <AssignmentStatusBadge status={assignment.status} grade={assignment.grade} maxMarks={assignment.maxMarks} />
                </div>
                <h1 className="mt-1.5 text-xl font-bold tracking-tight text-foreground">{assignment.title}</h1>
                <p className="mt-1 text-xs text-muted-foreground">
                  <Link href={`/courses/${assignment.courseId}`} className="font-medium text-brand hover:underline">
                    {assignment.courseCode} · {assignment.courseName}
                  </Link>
                  {"  ·  "}
                  {instructor ?? "Course instructor"}
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  Published {formatDate(assignment.publishedAt)} ({formatRelative(assignment.publishedAt)})
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <PriorityBadge priority={assignment.priority} />
              <DifficultyBadge difficulty={assignment.difficulty} />
            </div>
          </div>
        </div>
      </motion.section>

      {/* ---------- Two-column body ---------- */}
      <div className="grid gap-4 lg:grid-cols-3">
        {/* Left: description, instructions, attachments, late policy */}
        <div className="space-y-4 lg:col-span-2">
          <CardSection label="Description" delay={0.05}>
            <SectionTitle title="Description" />
            <p className="text-sm leading-relaxed text-foreground/90">{assignment.description}</p>
          </CardSection>

          <CardSection label="Instructions" delay={0.1}>
            <SectionTitle title="Instructions" subtitle={`${assignment.instructions.length} steps to complete`} />
            <ol className="space-y-2.5">
              {assignment.instructions.map((step, i) => (
                <li key={i} className="flex items-start gap-3 text-sm text-foreground/90">
                  <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand-soft text-[11px] font-semibold text-brand">
                    {i + 1}
                  </span>
                  <span className="leading-relaxed">{step}</span>
                </li>
              ))}
            </ol>
          </CardSection>

          <CardSection label="Attachments" delay={0.15}>
            <SectionTitle
              title="Attachments"
              subtitle={assignment.attachments.length ? `${assignment.attachments.length} file(s) provided by ${instructor ?? "your instructor"}` : "No attachments"}
              actions={<Paperclip className="h-3.5 w-3.5 text-muted-foreground" />}
            />
            {assignment.attachments.length === 0 ? (
              <p className="rounded-lg border border-dashed border-border bg-muted/30 px-3 py-4 text-center text-xs text-muted-foreground">
                This assignment has no course materials attached.
              </p>
            ) : (
              <ul className="space-y-2">
                {assignment.attachments.map((f) => (
                  <li
                    key={f.name}
                    className="flex items-center gap-3 rounded-lg border border-border/70 bg-card px-3 py-2.5"
                  >
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-info-soft text-info">
                      <FileText className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs font-medium text-foreground">{f.name}</p>
                      <p className="text-[11px] text-muted-foreground">
                        {f.size} · {f.type.toUpperCase()}
                      </p>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-7 gap-1 bg-card px-2 text-[11px]"
                      onClick={() => {
                        const task = f.id
                          ? api.downloadFile(f.id, f.name)
                          : Promise.resolve(api.downloadText(f.name, `Attachment: ${f.name}\n\nThis attachment is available in the course materials.`));
                        void task.catch((error) => toast.error("Download failed", { description: errorMessage(error) }));
                      }}
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </CardSection>

          {/* Late policy callout */}
          <motion.div
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.3, delay: 0.2 }}
            className="flex items-start gap-3 rounded-xl border border-warning/30 bg-warning-soft p-4"
            role="note"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <div>
              <p className="text-xs font-semibold text-foreground">Late policy</p>
              <p className="mt-0.5 text-xs text-foreground/80">{assignment.latePolicy}</p>
            </div>
          </motion.div>
        </div>

        {/* Right rail */}
        <div className="space-y-4">
          <CardSection label="Assignment meta" delay={0.05}>
            {/* Approved extension callout — distinctly above the original deadline */}
            {extendedDeadline && (
              <div className="mb-4 flex items-start gap-2.5 rounded-lg border border-success/30 bg-success-soft p-3">
                <CalendarClock className="mt-0.5 h-4 w-4 shrink-0 text-success" />
                <div>
                  <p className="text-xs font-semibold text-success">Approved extension</p>
                  <p className="mt-0.5 text-xs text-foreground/80">
                    New deadline <span className="font-semibold text-foreground">{formatDateTime(extendedDeadline)}</span>
                  </p>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">
                    Original class deadline: {formatDateTime(assignment.dueAt)}
                  </p>
                </div>
              </div>
            )}

            <p className="text-xs font-medium text-muted-foreground">
              {extendedDeadline ? "Original due date & time" : "Due date & time"}
            </p>
            <p className="mt-1 flex items-center gap-2 text-lg font-semibold text-foreground">
              <CalendarDays className="h-4.5 w-4.5 text-brand" />
              {formatDateTime(assignment.dueAt)}
            </p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">{formatRelative(assignment.dueAt)}</p>

            <dl className="mt-4 space-y-2.5 border-t border-border/60 pt-4 text-xs">
              <div className="flex items-center justify-between">
                <dt className="flex items-center gap-1.5 text-muted-foreground"><Target className="h-3.5 w-3.5" />Max marks</dt>
                <dd className="font-semibold text-foreground">{assignment.maxMarks}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="flex items-center gap-1.5 text-muted-foreground"><Gauge className="h-3.5 w-3.5" />Weightage</dt>
                <dd className="font-semibold text-foreground">{assignment.weightage}% of final grade</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="flex items-center gap-1.5 text-muted-foreground"><Clock className="h-3.5 w-3.5" />Estimated effort</dt>
                <dd className="font-semibold text-foreground">{assignment.estimatedHours}h</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="flex items-center gap-1.5 text-muted-foreground"><ListOrdered className="h-3.5 w-3.5" />Instructions</dt>
                <dd className="font-semibold text-foreground">{assignment.instructions.length} steps</dd>
              </div>
            </dl>
          </CardSection>

          {/* Status-driven CTA rail */}
          <StatusRail
            assignment={assignment}
            onViewSubmission={scrollToHistory}
            scrolledToHistory={scrolledToHistory}
          />
          <MyEstimateCard assessmentId={assignment.id} />
          {assignment.type === "project_milestone" && <ProjectMilestones assessmentId={assignment.id} />}
        </div>
      </div>

      {/* ---------- Submission history ---------- */}
      <section id="submission-history" className="scroll-mt-24" aria-label="Submission history">
        <SectionTitle
          title="Submission history"
          subtitle={subsLoading ? "Loading…" : `${assignmentSubmissions.length} submission${assignmentSubmissions.length === 1 ? "" : "s"} on record`}
        />
        {subsLoading ? (
          <div className="space-y-3">
            <Skeleton className="h-16 w-full rounded-lg" />
            <Skeleton className="h-16 w-full rounded-lg" />
          </div>
        ) : (
          <SubmissionHistory submissions={assignmentSubmissions} />
        )}
      </section>
    </div>
  );
}

// ============================================================
// StatusRail — right-rail CTA that changes with assignment state
// ============================================================

function StatusRail({
  assignment, onViewSubmission, scrolledToHistory,
}: {
  assignment: Assignment;
  onViewSubmission: () => void;
  scrolledToHistory: boolean;
}) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, delay: 0.1 }}
      className="space-y-4 rounded-xl border border-border/70 bg-card p-5 shadow-card"
      aria-label="Actions"
    >
      <SectionTitle title="Actions" />

      {assignment.status === "pending" && (
        <>
          <Button asChild className="h-10 w-full gap-2 bg-brand text-white hover:bg-brand/90">
            <Link href={`/assignments/${assignment.id}/submit`}>
              <FileText className="h-4 w-4" />
              Submit work
            </Link>
          </Button>
          <p className="text-center text-[11px] text-muted-foreground">
            Due {formatDateTime(assignment.dueAt)} — submit before the deadline to avoid penalties.
          </p>
        </>
      )}

      {assignment.status === "submitted" && (
        <>
          <div className="flex items-start gap-2.5 rounded-lg border border-info/30 bg-info-soft p-3">
            <FileText className="mt-0.5 h-4 w-4 shrink-0 text-info" />
            <div>
              <p className="text-xs font-semibold text-info">Awaiting grading</p>
              <p className="mt-0.5 text-xs text-foreground/80">
                Submitted {assignment.submittedAt ? formatDateTime(assignment.submittedAt) : "recently"} ({assignment.submittedAt ? formatRelative(assignment.submittedAt) : ""}).
              </p>
            </div>
          </div>
          <Button variant="outline" className="w-full bg-card" onClick={onViewSubmission}>
            {scrolledToHistory ? "Viewing submission history" : "View submission"}
          </Button>
        </>
      )}

      {assignment.status === "graded" && (
        <div className="space-y-4">
          <div className="flex items-center gap-4">
            <ProgressRing
              value={assignment.maxMarks ? ((assignment.grade ?? 0) / assignment.maxMarks) * 100 : 0}
              size={92}
              strokeWidth={9}
              color={assignment.maxMarks && (assignment.grade ?? 0) / assignment.maxMarks >= 0.6 ? "#10B981" : "#F59E0B"}
            >
              <span className="text-xl font-bold text-foreground">{assignment.grade}</span>
              <span className="text-[10px] text-muted-foreground">/ {assignment.maxMarks}</span>
            </ProgressRing>
            <div>
              <p className="text-xs font-semibold text-foreground">Grade published</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                {(assignment.maxMarks ? ((assignment.grade ?? 0) / assignment.maxMarks) * 100 : 0).toFixed(0)}% · worth {assignment.weightage}% of final grade
              </p>
              <p className="mt-1 text-[11px] text-muted-foreground">Submitted {assignment.submittedAt ? formatRelative(assignment.submittedAt) : ""}</p>
            </div>
          </div>
          {assignment.feedback && (
            <div className="rounded-lg border border-border/70 bg-muted/40 p-3">
              <p className="flex items-center gap-1.5 text-[11px] font-semibold text-muted-foreground">
                <MessageSquareQuote className="h-3.5 w-3.5" />
                Instructor feedback
              </p>
              <blockquote className="mt-1.5 border-l-2 border-brand pl-2.5 text-xs leading-relaxed text-foreground/90">
                “{assignment.feedback}”
              </blockquote>
            </div>
          )}
        </div>
      )}

      {assignment.status === "overdue" && (
        <>
          <div className="rounded-lg border border-danger/30 bg-danger-soft p-3" role="alert">
            <p className="flex items-center gap-1.5 text-xs font-semibold text-danger">
              <AlertTriangle className="h-4 w-4" />
              Overdue — late window active
            </p>
            <ul className="mt-2 space-y-1 text-[11px] leading-relaxed text-foreground/80">
              <li>• Late by {assignment.lateByHours ?? 0} hours beyond the {formatDateTime(assignment.dueAt)} deadline.</li>
              <li>• Current penalty applied: <span className="font-semibold text-danger">{assignment.penaltyApplied ?? 0}%</span> per the late policy.</li>
              <li>• Submitting now does not restore the original marks — <span className="font-medium">adjusted marks</span> are calculated by your instructor after grading (e.g. {assignment.maxMarks} → −{assignment.penaltyApplied ?? 0}%).</li>
            </ul>
          </div>
          <Button asChild className="h-10 w-full gap-2 bg-brand text-white hover:bg-brand/90">
            <Link href={`/assignments/${assignment.id}/submit`}>
              <FileText className="h-4 w-4" />
              Submit late
            </Link>
          </Button>
        </>
      )}

      <Button asChild variant="outline" className="w-full gap-2 bg-card">
        <Link href={`/extensions?assignment=${assignment.id}`}>
          <Hourglass className="h-4 w-4" />
          Request Extension
        </Link>
      </Button>
    </motion.section>
  );
}
