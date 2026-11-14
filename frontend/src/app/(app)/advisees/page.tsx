"use client";

// Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { Users } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useCapabilities } from "@/hooks/use-capabilities";
import { AdviseeTimeDialog } from "@/components/features/advisor/advisee-time-dialog";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";
import { PageTransition } from "@/components/common/page-transition";

interface Advisee {
  id: string; name: string; program?: string; riskLevel?: string; gpa?: number;
  attendance?: number; pending?: number; overdue?: number;
  successProbability?: number; priorityScore?: number; visibility?: string;
}

// Features F11/F16/F22 — advisor caseload: dashboard summary (F11), time vs estimate (F16),
// early-warning ranking (F22).

export default function AdviseesPage() {
  const q = useQuery({ queryKey: ["advisees"], queryFn: () => api.getAdvisees() });
  const advisees = (q.data ?? []) as Advisee[];
  const paged = usePagination(advisees);
  const { can } = useCapabilities();
  const canTime = can("timelogs.advisee"); // F16

  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Advisees"
        subtitle="Your caseload ranked by the ML success model — intervene where the score is lowest"
      />
      {q.isLoading && <div className="space-y-2">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-16 w-full" />)}</div>}
      {!q.isLoading && advisees.length === 0 && (
        <EmptyState icon={Users} title="No advisees flagged" description="When the model flags students in your caseload, they appear here ranked by priority." />
      )}
      <div className="space-y-2.5">
        {paged.items.map((s, i) => (
          <Card key={s.id} className="shadow-card">
            <CardContent className="flex flex-wrap items-center gap-4 p-4">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-navy text-xs font-bold text-white">#{paged.from + i}</span>
              <div className="min-w-40 flex-1">
                <p className="text-sm font-semibold text-foreground">{s.name}</p>
                <p className="text-[11px] text-muted-foreground">{s.program ?? "—"} · GPA {s.gpa?.toFixed(1) ?? "—"} · attendance {s.attendance ?? "—"}%</p>
              </div>
              <div className="w-40 space-y-1">
                <div className="flex justify-between text-[10px] text-muted-foreground"><span>Success probability</span><span className="font-semibold text-foreground">{Math.round((s.successProbability ?? 0) * 100)}%</span></div>
                <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                  <div className={cn("h-full rounded-full", (s.successProbability ?? 0) >= 0.6 ? "bg-success" : (s.successProbability ?? 0) >= 0.4 ? "bg-warning" : "bg-danger")} style={{ width: `${(s.successProbability ?? 0) * 100}%` }} />
                </div>
              </div>
              <div className="text-right text-[11px] text-muted-foreground">
                {s.pending ?? 0} pending · {s.overdue ?? 0} overdue
              </div>
              <StatusBadge
                tone={s.riskLevel === "critical" ? "danger" : s.riskLevel === "high" ? "warning" : "info"}
              >
                {(s.riskLevel ?? "watch").replace("_", " ")}
              </StatusBadge>
              {canTime && s.visibility === "detail" && <AdviseeTimeDialog studentId={s.id} studentName={s.name} />}
            </CardContent>
          </Card>
        ))}
      </div>
      <PaginationBar {...paged} onPageChange={paged.setPage} noun="advisees" />
    </PageTransition>
  );
}
