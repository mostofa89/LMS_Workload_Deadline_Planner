"use client";

// Feature F13 / FR-13 — Deadline Clash and Overload Detection

import { CalendarArrowDown } from "lucide-react";
import { SeverityBadge, SeverityCard } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import type { TermAlert } from "@/types";

/** "Mon, 28 Dec" for a calendar date ("YYYY-MM-DD"), which has no time zone. */
const fmtDay = (date: string) =>
  new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(date));

function titleOf(alert: TermAlert): string {
  if (alert.type === "daily_overload") return `Too much work on ${fmtDay(alert.date!)}`;
  if (alert.type === "weekly_overload") return `Too much work in the week of ${fmtDay(alert.week_start!)}`;
  return `${alert.assessments.map((a) => a.title).join(" and ")} are due close together`;
}

export function TermAlertCard({
  alert, timeZone, showAffected, onDismiss,
}: {
  alert: TermAlert;
  timeZone: string;
  /** Staff see how many students an alert is about. */
  showAffected: boolean;
  onDismiss?: () => void;
}) {
  const fmtTime = (at: string) =>
    new Intl.DateTimeFormat("en-GB", { timeZone, weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(at));
  const courses = [...new Set(alert.assessments.map((a) => a.course_code))];
  const title = titleOf(alert);

  return (
    <SeverityCard severity={alert.severity}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="min-w-0 text-sm font-semibold text-foreground">{title}</h3>
        <SeverityBadge severity={alert.severity} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {courses.map((code) => (
          <span key={code} className="rounded-md bg-brand-soft px-1.5 py-0.5 text-[10px] font-semibold text-brand">{code}</span>
        ))}
        {showAffected && (
          <span className="text-[11px] text-muted-foreground">
            {alert.affected_students} {alert.affected_students === 1 ? "student" : "students"} affected
          </span>
        )}
      </div>
      <p className="mt-2 text-xs text-foreground">
        {alert.hours === undefined
          ? `Due ${alert.within_hours} hours apart.`
          : `${alert.hours} hours of work, over the limit of ${alert.threshold_hours} hours${alert.affected_students > 1 ? " (added up over the affected students)" : ""}.`}
      </p>
      <ul className="mt-2.5 space-y-1.5">
        {alert.assessments.map((a) => {
          const better = alert.suggestions?.[a.id];
          return (
            <li key={a.id} className="text-xs">
              <div className="flex flex-wrap items-center justify-between gap-x-2">
                <span className="font-medium text-foreground">{a.title}</span>
                <span className="text-muted-foreground">Due {fmtTime(a.due_at)}</span>
              </div>
              {better && (
                <p className="mt-0.5 flex items-center gap-1 text-[11px] text-muted-foreground">
                  <CalendarArrowDown className="h-3 w-3" /> A better date would be {fmtTime(better)}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      {onDismiss && (
        <Button variant="outline" size="sm" className="mt-3 h-7 bg-card text-[11px]" onClick={onDismiss} aria-label={`Dismiss for this session: ${title}`}>
          Dismiss for this session
        </Button>
      )}
    </SeverityCard>
  );
}
