"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { EmptyState } from "@/components/common/states";
import { StatusBadge, SeverityCard } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { fmtDate } from "@/components/features/instructor/instructor-shared";
import { CheckCircle2, Lightbulb, ShieldAlert } from "lucide-react";
import type { Exam } from "@/types";

// ============================================================
// Registrar — clash detection interface
// Prominent danger SeverityCards + auto-resolve suggestion
// ============================================================

export function ClashInterface({
  exams,
  onResolve,
}: {
  exams: Exam[];
  /** Callback performing the local status change after resolution. */
  onResolve: (exam: Exam) => void;
}) {
  const clashes = exams.filter((e) => e.status === "clash");

  if (!clashes.length) {
    return (
      <EmptyState
        icon={CheckCircle2}
        title="No exam clashes"
        description="Every exam has a unique room and time slot. New conflicts are detected automatically when scheduling."
        className="py-8"
      />
    );
  }

  return (
    <div className="space-y-3">
      {clashes.map((exam) => {
        const others = exams.filter(
          (e) =>
            e.id !== exam.id &&
            e.status !== "clash" &&
            e.date.slice(0, 10) === exam.date.slice(0, 10) &&
            e.startTime === exam.startTime &&
            e.room !== exam.room,
        );
        const partner = others[0];
        return (
          <SeverityCard key={exam.id} severity="critical">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-danger" />
                  <h3 className="text-xs font-semibold text-foreground">
                    Room &amp; time clash — {exam.courseCode} vs {partner?.courseCode ?? exam.clashWith?.split(" ·")[0]}
                  </h3>
                  <StatusBadge tone="danger">{exam.clashWith ?? "conflict"}</StatusBadge>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-muted-foreground">
                  {exam.courseCode} ({exam.courseName}) is booked in <span className="font-medium text-foreground">{exam.room}</span> on{" "}
                  {fmtDate(exam.date)} at {exam.startTime} — the same slot as {partner?.courseCode ?? "another exam"} in{" "}
                  {partner?.room ?? "Hall B"}. {exam.enrolled + (partner?.enrolled ?? 0)} students affected.
                </p>
                <p className="mt-2 flex items-start gap-1.5 rounded-md bg-warning-soft/70 p-2 text-[11px] leading-relaxed text-foreground">
                  <Lightbulb className="mt-0.5 h-3 w-3 shrink-0 text-warning" />
                  <span>
                    <span className="font-medium">Auto-resolve suggestion:</span> move {exam.courseCode} to Hall C on the
                    same date and time — Hall C seats 180 and is free in this slot.
                  </span>
                </p>
              </div>
              <Button
                size="sm"
                className="h-8 shrink-0 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90"
                onClick={() => onResolve(exam)}
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                Reschedule
              </Button>
            </div>
          </SeverityCard>
        );
      })}
    </div>
  );
}
