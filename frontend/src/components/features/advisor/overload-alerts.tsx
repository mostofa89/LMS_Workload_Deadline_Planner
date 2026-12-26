"use client";

// Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { Mail } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { SectionTitle } from "@/components/common/page-header";
import { SeverityCard, StatusBadge } from "@/components/common/badges";
import { TableSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import type { StudentRisk } from "@/types";
import { RISK_TONE } from "./advisor-utils";

/** Right rail — students whose weekly workload exceeds healthy capacity. */
export function OverloadAlerts() {
  const studentsQ = useQuery({ queryKey: ["students-at-risk"], queryFn: () => api.getStudentsAtRisk() });

  const overloaded = (studentsQ.data ?? []).filter((s: StudentRisk) => s.workloadStatus === "overloaded");

  const emailStudent = (name: string) => {
    toast.success("Load-reduction email sent", {
      description: `A workload check-in with reduction options was sent to ${name}.`,
    });
  };

  return (
    <div>
      <SectionTitle title="Workload overload alerts" description="Above the weekly healthy maximum (policy TH-2)" />
      <div className="space-y-2.5">
        {studentsQ.isLoading ? (
          <TableSkeleton rows={2} />
        ) : overloaded.length === 0 ? (
          <p className="rounded-xl border border-dashed border-border bg-card/50 px-4 py-6 text-center text-xs text-muted-foreground">
            No overload alerts — every monitored student is within capacity.
          </p>
        ) : (
          overloaded.map((s) => (
            <SeverityCard key={s.id} severity={s.riskLevel === "critical" ? "critical" : "high"}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="text-[13px] font-semibold text-foreground">{s.name}</p>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">
                    {s.studentId} · {s.missedDeadlines} missed deadlines · attendance {s.attendance}%
                  </p>
                </div>
                <StatusBadge tone={RISK_TONE[s.riskLevel]}>{s.riskLevel}</StatusBadge>
              </div>
              <div className="mt-2 flex items-center justify-between gap-2">
                <span className="text-[10px] text-muted-foreground">Weekly estimate exceeds capacity — suggest a load review.</span>
                <Button
                  size="sm"
                  variant="outline"
                  className="h-6 shrink-0 gap-1 bg-card px-2 text-[10px]"
                  onClick={() => emailStudent(s.name)}
                >
                  <Mail className="h-3 w-3" /> Email
                </Button>
              </div>
            </SeverityCard>
          ))
        )}
      </div>
    </div>
  );
}
