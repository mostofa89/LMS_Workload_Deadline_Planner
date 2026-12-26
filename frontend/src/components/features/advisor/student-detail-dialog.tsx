"use client";

// Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarCheck, ClipboardList, Lock, Mail, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { StatusBadge, WorkloadBadge } from "@/components/common/badges";
import { AreaTrendChart, MultiLineChart } from "@/components/charts/charts";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage } from "@/lib/api";
import type { StudentRisk } from "@/types";
import { initialsOf } from "@/components/features/instructor/instructor-shared";
import { INTERVENTION_LABEL, INTERVENTION_TONE, RISK_BAR_COLOR, RISK_TONE, SUGGESTED_INTERVENTIONS } from "./advisor-utils";

interface Props {
  studentId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function StudentDetailDialog({ studentId, open, onOpenChange }: Props) {
  const queryClient = useQueryClient();
  const studentsQ = useQuery({ queryKey: ["students-at-risk"], queryFn: () => api.getStudentsAtRisk(), enabled: open });

  const student = (studentsQ.data ?? []).find((s) => s.id === studentId) ?? null;

  const gpaData = (student?.gpaTrend ?? []).map((g, i) => ({ term: `T${i + 1}`, gpa: g }));
  const perfData = (student?.performanceTrend ?? []).map((p, i) => ({ week: `W${i + 1}`, score: p }));
  const gpaDelta = student ? Math.round((student.gpaTrend[student.gpaTrend.length - 1] - student.gpaTrend[0]) * 100) / 100 : 0;

  /** Local update of the intervention status — advisor is allowed to record monitoring actions. */
  const record = async (kind: "meeting" | "other", summary: string, days?: number) => {
    if (!student) return;
    try {
      const followUpOn = days ? new Date(Date.now() + days * 86400000).toISOString().slice(0, 10) : undefined;
      await api.addIntervention(student.id, { kind, summary, followUpOn });
      toast.success(kind === "meeting" ? "Meeting recorded" : "Added to monitoring", { description: "Saved to the student's advising record." });
      void queryClient.invalidateQueries({ queryKey: ["students-at-risk"] });
      void queryClient.invalidateQueries({ queryKey: ["advisees"] });
    } catch (e) {
      toast.error(errorMessage(e, "Couldn't save the intervention."));
    }
  };
  const addToMonitoring = () => void record("other", "Added to weekly monitoring", 7);
  const checkIn = async () => {
    if (!student) return;
    try {
      await api.startConversation([student.id], "Check-in", "Hi, I wanted to check in on how your courses are going this week. Would you like to meet?");
      toast.success("Check-in message sent", { description: `Sent to ${student.name} in Messages.` });
    } catch (e) {
      toast.error(errorMessage(e, "Couldn't send the message."));
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto scroll-slim">
        {studentsQ.isLoading || !student ? (
          <div className="space-y-4 p-2">
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-36 w-full" />
            <Skeleton className="h-36 w-full" />
          </div>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle className="flex flex-wrap items-center gap-3 text-left">
                <span
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-sm font-semibold text-white"
                  style={{ background: RISK_BAR_COLOR[student.riskLevel] }}
                >
                  {initialsOf(student.name)}
                </span>
                <span className="min-w-0">
                  <span className="block truncate text-base font-bold text-foreground">{student.name}</span>
                  <span className="block text-[11px] font-normal text-muted-foreground">
                    {student.studentId} · {student.department} · {student.program ?? "—"}
                  </span>
                </span>
                <span className="ml-auto flex items-center gap-1.5">
                  <StatusBadge tone={RISK_TONE[student.riskLevel]}>{student.riskLevel} risk</StatusBadge>
                  <WorkloadBadge status={student.workloadStatus} />
                </span>
              </DialogTitle>
            </DialogHeader>

            {/* Stats grid */}
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {[
                { label: "Risk score", value: `${student.riskScore}/100` },
                { label: "Missed deadlines", value: student.missedDeadlines },
                { label: "Late submissions", value: student.lateSubmissions },
                { label: "Attendance", value: `${student.attendance}%` },
              ].map((stat) => (
                <div key={stat.label} className="rounded-lg bg-muted/50 px-3 py-2.5">
                  <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">{stat.label}</p>
                  <p className="mt-0.5 text-lg font-semibold text-foreground">{stat.value}</p>
                </div>
              ))}
            </div>

            {/* GPA trend */}
            <div className="rounded-lg border border-border/60 p-3">
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold text-foreground">GPA trend · last 6 terms</p>
                <span className={`text-[11px] font-medium ${gpaDelta < 0 ? "text-danger" : "text-success"}`}>
                  {gpaDelta > 0 ? "+" : ""}{gpaDelta.toFixed(2)} pts
                </span>
              </div>
              <MultiLineChart
                data={gpaData}
                xKey="term"
                series={[{ key: "gpa", color: RISK_BAR_COLOR[student.riskLevel], label: "GPA" }]}
                height={130}
                valueFormatter={(v) => v.toFixed(2)}
              />
            </div>

            {/* Performance trend */}
            <div className="rounded-lg border border-border/60 p-3">
              <p className="text-xs font-semibold text-foreground">Performance trend · weekly scores</p>
              <AreaTrendChart
                data={perfData}
                xKey="week"
                series={[{ key: "score", color: "#8B5CF6", label: "Score %" }]}
                height={130}
                valueFormatter={(v) => `${v}%`}
              />
            </div>

            {/* Workload + intervention status */}
            <div className="flex flex-wrap items-center gap-2 rounded-lg bg-muted/50 px-3 py-2.5">
              <span className="text-[11px] font-medium text-muted-foreground">Workload:</span>
              <WorkloadBadge status={student.workloadStatus} />
              <span className="ml-2 text-[11px] font-medium text-muted-foreground">Intervention:</span>
              <StatusBadge tone={INTERVENTION_TONE[student.interventionStatus ?? "none"]} dot={student.interventionStatus !== "none"}>
                {INTERVENTION_LABEL[student.interventionStatus ?? "none"]}
              </StatusBadge>
            </div>

            {/* Suggested interventions */}
            <div className="rounded-lg border border-border/60 p-3">
              <p className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <ShieldCheck className="h-3.5 w-3.5 text-brand" /> Suggested interventions
              </p>
              <ul className="mt-2 space-y-2">
                {SUGGESTED_INTERVENTIONS[student.riskLevel].map((item) => (
                  <li key={item.title} className="flex items-start gap-2">
                    <ClipboardList className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <div>
                      <p className="text-xs font-medium text-foreground">{item.title}</p>
                      <p className="text-[11px] leading-relaxed text-muted-foreground">{item.detail}</p>
                    </div>
                  </li>
                ))}
              </ul>
            </div>

            {/* Actions */}
            <div className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
              <Button
                size="sm"
                className="h-8 gap-1.5 bg-brand text-white hover:bg-brand/90"
                onClick={() => void record("meeting", "Advising meeting planned", 3)}
              >
                <CalendarCheck className="h-3.5 w-3.5" /> Record meeting (follow up in 3 days)
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 bg-card"
                onClick={() => void checkIn()}
              >
                <Mail className="h-3.5 w-3.5" /> Send check-in message
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 bg-card"
                disabled={student.interventionStatus === "monitoring" || student.interventionStatus === "meeting_scheduled"}
                onClick={addToMonitoring}
              >
                <ClipboardList className="h-3.5 w-3.5" />
                {student.interventionStatus === "monitoring" || student.interventionStatus === "meeting_scheduled"
                  ? "Already monitored"
                  : "Add to monitoring"}
              </Button>
              <span className="ml-auto inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">
                <Lock className="h-3 w-3" /> Data shown per FERPA-visible fields
              </span>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
