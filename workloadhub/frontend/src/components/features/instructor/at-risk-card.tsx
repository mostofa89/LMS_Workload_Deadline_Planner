"use client";

// Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { CalendarX2, ChevronRight, TimerReset } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { initialsOf } from "./instructor-shared";
import { RISK_BAR_COLOR } from "@/components/features/advisor/advisor-utils";

// ============================================================
// At-risk students — top 3 by risk score, linking to the
// advisor console for the full intervention view.
// ============================================================

export function AtRiskCard() {
  const riskQ = useQuery({ queryKey: ["students-at-risk"], queryFn: () => api.getStudentsAtRisk() });

  if (riskQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="flex items-center gap-3">
            <Skeleton className="h-8 w-8 rounded-full" />
            <div className="flex-1 space-y-1.5">
              <Skeleton className="h-3 w-28" />
              <Skeleton className="h-2 w-full" />
            </div>
          </div>
        ))}
      </div>
    );
  }

  const top = [...(riskQ.data ?? [])].sort((a, b) => b.riskScore - a.riskScore).slice(0, 3);

  if (top.length === 0) {
    return <EmptyState icon={TimerReset} title="No at-risk students" description="No students currently flagged in your courses." className="py-8" />;
  }

  return (
    <div className="space-y-2">
      {top.map((s) => {
        const color = RISK_BAR_COLOR[s.riskLevel] ?? "#F59E0B";
        return (
          <Link
            key={s.id}
            href="/analytics"
            className="group flex items-center gap-3 rounded-lg border border-border/60 bg-card p-2.5 transition-all hover:border-border hover:shadow-card-hover"
          >
            <div
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold"
              style={{ backgroundColor: `${color}1a`, color }}
            >
              {initialsOf(s.name)}
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <p className="truncate text-[13px] font-medium text-foreground">{s.name}</p>
                <span className="shrink-0 text-[11px] font-semibold" style={{ color }}>
                  {s.riskScore}
                </span>
              </div>
              <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted">
                <div className="h-full rounded-full transition-all duration-700" style={{ width: `${s.riskScore}%`, backgroundColor: color }} />
              </div>
              <div className="mt-1 flex items-center gap-2 text-[10px] text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  <CalendarX2 className="h-3 w-3" />
                  {s.missedDeadlines} missed deadlines
                </span>
                <span>·</span>
                <span>{s.lateSubmissions} late</span>
                <span>·</span>
                <span>{s.attendance}% attendance</span>
              </div>
            </div>
            <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5" />
          </Link>
        );
      })}
      <p className="pt-1 text-right text-[11px] text-muted-foreground">
        Full intervention history lives in the{" "}
        <Link href="/analytics" className="font-medium text-brand hover:underline">
          advisor console
        </Link>
      </p>
    </div>
  );
}
