"use client";

// Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)

import { useRouter } from "next/navigation";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { CalendarArrowDown, ShieldAlert, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { SectionTitle } from "@/components/common/page-header";
import { SeverityBadge, SeverityCard } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { courseColor, fmtDate, fmtDateTime } from "./planner-utils";

export function ClashDetection() {
  const router = useRouter();
  const { data, isLoading } = useQuery({ queryKey: ["clash-alerts"], queryFn: () => api.getClashAlerts() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses });
  const courses = coursesQ.data ?? [];
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());

  const alerts = (data ?? []).filter((a) => !dismissed.has(a.id));

  const dismiss = (id: string, title: string) => {
    setDismissed((prev) => new Set(prev).add(id));
    toast.info("Alert dismissed", { description: `"${title}" won't resurface this session.` });
  };

  // Students can't move deadlines; they ask for an extension (the instructor decides).
  const suggestMove = (date: string, course: string) => {
    void date;
    void course;
    router.push("/extensions");
  };

  return (
    <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <SectionTitle titleClassName="text-sm"
        title="Deadline Clash Detection"
        description="Conflicts detected across courses this week"
        actions={
          isLoading ? (
            <Skeleton className="h-5 w-10 rounded-full" />
          ) : (
            <span
              className={cn(
                "inline-flex h-5 min-w-5 items-center justify-center rounded-full px-1.5 text-[11px] font-semibold text-white",
                alerts.length > 0 ? "bg-danger" : "bg-muted text-muted-foreground",
              )}
            >
              {alerts.length}
            </span>
          )
        }
      />

      {isLoading ? (
        <div className="space-y-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-40 w-full rounded-lg" />
          ))}
        </div>
      ) : alerts.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-border bg-muted/30 px-6 py-8 text-center">
          <ShieldAlert className="h-6 w-6 text-success" />
          <p className="mt-2 text-sm font-semibold text-foreground">No clashes detected</p>
          <p className="mt-1 text-xs text-muted-foreground">Your deadline schedule looks healthy right now.</p>
        </div>
      ) : (
        <div className="max-h-[560px] space-y-3 overflow-y-auto scroll-slim pr-0.5">
          <AnimatePresence initial={false}>
            {alerts.map((alert) => (
              <motion.div
                key={alert.id}
                layout
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.96 }}
                transition={{ duration: 0.25 }}
              >
                <SeverityCard severity={alert.severity}>
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <SeverityBadge severity={alert.severity} />
                      <h4 className="truncate text-sm font-semibold text-foreground">{alert.title}</h4>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-7 w-7 shrink-0 text-muted-foreground hover:text-danger"
                      onClick={() => dismiss(alert.id, alert.title)}
                      aria-label={`Dismiss alert: ${alert.title}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>

                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    {alert.affectedCourses.map((code) => (
                      <span
                        key={code}
                        className="rounded-md px-1.5 py-0.5 text-[10px] font-semibold text-white"
                        style={{ background: courseColor(code, courses) }}
                      >
                        {code}
                      </span>
                    ))}
                    <span className="ml-auto rounded-full bg-danger-soft px-2 py-0.5 text-[11px] font-semibold text-danger">
                      {alert.combinedWorkloadHours}h combined
                    </span>
                  </div>

                  {alert.conflictingDeadlines.length > 0 && (
                    <ul className="mt-2.5 space-y-1">
                      {alert.conflictingDeadlines.map((d, index) => (
                        <li key={`${d.title}-${d.dueAt}-${index}`} className="flex items-center justify-between gap-2 text-xs">
                          <span className="truncate text-foreground">{d.title}</span>
                          <span className="whitespace-nowrap font-medium text-muted-foreground">{fmtDateTime(d.dueAt)}</span>
                        </li>
                      ))}
                    </ul>
                  )}

                  <p className="mt-2.5 rounded-md bg-muted/60 px-2.5 py-2 text-[11px] leading-relaxed text-muted-foreground">
                    <span className="font-semibold text-foreground">Recommendation · </span>
                    {alert.recommendation}
                  </p>

                  {alert.suggestedAlternativeDates.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                      <CalendarArrowDown className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Suggested moves</span>
                      {alert.suggestedAlternativeDates.map((date) => (
                        <button
                          key={date}
                          type="button"
                          onClick={() => suggestMove(date, alert.affectedCourses[0] ?? "Course")}
                          className="rounded-full border border-border bg-background px-2 py-0.5 text-[11px] font-medium text-foreground transition-colors hover:border-brand hover:bg-brand-soft hover:text-brand"
                        >
                          Move to {fmtDate(date)}
                        </button>
                      ))}
                    </div>
                  )}
                </SeverityCard>
              </motion.div>
            ))}
          </AnimatePresence>
        </div>
      )}
    </div>
  );
}
