"use client";

// Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)

import { useQuery } from "@tanstack/react-query";
import { Mail, PhoneCall } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { SectionTitle } from "@/components/common/page-header";
import { StatusBadge, WorkloadBadge } from "@/components/common/badges";
import { TableSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import { initialsOf } from "@/components/features/instructor/instructor-shared";
import { RISK_BAR_COLOR, RISK_TONE } from "./advisor-utils";

/** Students with 3+ missed deadlines — escalation threshold per policy TH-4. */
export function RepeatedMissedDeadlines() {
  const studentsQ = useQuery({ queryKey: ["students-at-risk"], queryFn: () => api.getStudentsAtRisk() });

  const flagged = (studentsQ.data ?? []).filter((s) => s.missedDeadlines >= 3).sort((a, b) => b.missedDeadlines - a.missedDeadlines);

  const sendEmail = (name: string) => {
    toast.success("Email drafted", {
      description: `A deadline-recovery plan email was drafted for ${name} — review and send from your outbox.`,
    });
  };

  const logCall = (name: string) => {
    toast.success("Follow-up call scheduled", {
      description: `A 15-minute check-in call with ${name} was added to your advising calendar.`,
    });
  };

  return (
    <section>
      <SectionTitle
        title="Students with repeated missed deadlines"
        description="Escalation threshold reached — 3 or more missed deadlines this term (policy TH-4). Direct contact recommended."
      />
      {studentsQ.isLoading ? (
        <TableSkeleton rows={3} />
      ) : flagged.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border bg-card/50 px-4 py-6 text-center text-xs text-muted-foreground">
          No students above the escalation threshold.
        </p>
      ) : (
        <div className="rounded-xl border border-border/70 bg-card shadow-card">
          <div className="divide-y divide-border/60">
            {flagged.map((s) => (
              <div key={s.id} className="flex flex-wrap items-center gap-3 px-4 py-3 transition-colors hover:bg-brand-soft/20">
                <span
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold text-white"
                  style={{ background: RISK_BAR_COLOR[s.riskLevel] }}
                >
                  {initialsOf(s.name)}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[13px] font-medium text-foreground">{s.name}</p>
                  <p className="text-[10px] text-muted-foreground">{s.studentId} · {s.department} · {s.program}</p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <StatusBadge tone="danger">{s.missedDeadlines} missed</StatusBadge>
                  <StatusBadge tone="warning">{s.lateSubmissions} late</StatusBadge>
                  <StatusBadge tone={RISK_TONE[s.riskLevel]}>{s.riskLevel} risk</StatusBadge>
                  <WorkloadBadge status={s.workloadStatus} />
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 gap-1.5 bg-card text-[11px]"
                    onClick={() => sendEmail(s.name)}
                  >
                    <Mail className="h-3 w-3" /> Email
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 gap-1.5 bg-card text-[11px]"
                    onClick={() => logCall(s.name)}
                  >
                    <PhoneCall className="h-3 w-3" /> Log call
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
