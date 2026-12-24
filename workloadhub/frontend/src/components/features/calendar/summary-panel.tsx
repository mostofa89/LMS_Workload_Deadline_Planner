"use client";

// Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)

import { Fragment, useMemo } from "react";
import { AlertTriangle, BookOpenCheck, CalendarCheck, Clock } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/common/states";
import { format, isSameDay, isToday, isWithinInterval, addDays, startOfDay } from "date-fns";
import type { CalendarEvent, Assessment } from "@/types";
import { eventColor } from "./calendar-utils";

// ============================================================
// Right summary rail — Today / Upcoming (7d) / Overdue /
// Important examinations. Compact rows with colour-coded left
// borders matching the calendar legend.
// ============================================================

function EventRow({ event, sub }: { event: CalendarEvent; sub: string }) {
  return (
    <div
      className="flex items-center justify-between gap-2 border-l-2 py-1.5 pl-2.5 pr-1"
      style={{ borderColor: eventColor(event) }}
    >
      <div className="min-w-0">
        <p className="truncate text-xs font-medium text-foreground">{event.title}</p>
        <p className="text-[10px] text-muted-foreground">{sub} · {event.courseCode}</p>
      </div>
    </div>
  );
}

interface SummaryPanelProps {
  events: CalendarEvent[];
  assessments: Assessment[];
}

export function SummaryPanel({ events, assessments }: SummaryPanelProps) {
  const now = new Date();

  const todays = useMemo(
    () => events.filter((e) => isSameDay(new Date(e.start), now)),
    [events, now],
  );

  const upcomingGroups = useMemo(() => {
    const end = addDays(startOfDay(now), 8);
    const inWindow = events
      .filter((e) => {
        const d = new Date(e.start);
        return d > now && isWithinInterval(d, { start: startOfDay(now), end });
      })
      .sort((a, b) => new Date(a.start).getTime() - new Date(b.start).getTime());

    const groups: { label: string; events: CalendarEvent[] }[] = [];
    for (let i = 1; i <= 7; i++) {
      const day = addDays(startOfDay(now), i);
      const dayEvents = inWindow.filter((e) => isSameDay(new Date(e.start), day));
      if (dayEvents.length) {
        groups.push({
          label: i === 1 ? "Tomorrow" : format(day, "EEEE, d MMM"),
          events: dayEvents,
        });
      }
    }
    return groups;
  }, [events, now]);

  const overdue = useMemo(
    () =>
      events
        .filter((e) => e.status === "overdue")
        .sort((a, b) => new Date(a.start).getTime() - new Date(b.start).getTime()),
    [events],
  );

  const exams = useMemo(() => {
    const fromEvents: { title: string; courseCode: string; at: string }[] = events
      .filter((e) => e.type === "exam")
      .map((e) => ({ title: e.title, courseCode: e.courseCode, at: e.start }));
    const fromAssessments: { title: string; courseCode: string; at: string }[] = assessments
      .filter((a) => a.type === "exam")
      .map((a) => ({ title: a.title, courseCode: a.courseCode, at: a.dueAt }));
    const seen = new Set<string>();
    return [...fromEvents, ...fromAssessments]
      .filter((e) => (seen.has(e.title) ? false : (seen.add(e.title), true)))
      .sort((a, b) => new Date(a.at).getTime() - new Date(b.at).getTime());
  }, [events, assessments]);

  return (
    <div className="space-y-4">
      {/* Today */}
      <Card className="rounded-xl border-border/70 shadow-card">
        <CardHeader className="flex flex-row items-center gap-2 p-4 pb-2">
          <CalendarCheck className="h-4 w-4 text-brand" />
          <CardTitle className="text-sm font-semibold">Today</CardTitle>
          {todays.length > 0 && (
            <span className="ml-auto rounded-full bg-brand-soft px-2 py-0.5 text-[11px] font-semibold text-brand">
              {todays.length}
            </span>
          )}
        </CardHeader>
        <CardContent className="p-4 pt-0">
          {todays.length ? (
            <div className="divide-y divide-border/50">
              {todays.map((e) => (
                <EventRow key={e.id} event={e} sub={e.allDay ? "All day" : format(new Date(e.start), "HH:mm")} />
              ))}
            </div>
          ) : (
            <EmptyState icon={CalendarCheck} title="Nothing due today" className="py-6" />
          )}
        </CardContent>
      </Card>

      {/* Upcoming — next 7 days */}
      <Card className="rounded-xl border-border/70 shadow-card">
        <CardHeader className="flex flex-row items-center gap-2 p-4 pb-2">
          <Clock className="h-4 w-4 text-info" />
          <CardTitle className="text-sm font-semibold">Upcoming · next 7 days</CardTitle>
        </CardHeader>
        <CardContent className="max-h-64 space-y-3 overflow-y-auto p-4 pt-0 scroll-slim">
          {upcomingGroups.length ? (
            upcomingGroups.map((g) => (
              <Fragment key={g.label}>
                <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">{g.label}</p>
                <div className="divide-y divide-border/50">
                  {g.events.map((e) => (
                    <EventRow key={e.id} event={e} sub={isToday(new Date(e.start)) ? "Today" : format(new Date(e.start), "HH:mm")} />
                  ))}
                </div>
              </Fragment>
            ))
          ) : (
            <p className="py-3 text-center text-xs text-muted-foreground">No deadlines in the next 7 days.</p>
          )}
        </CardContent>
      </Card>

      {/* Overdue — danger tinted */}
      <Card className="rounded-xl border-danger/30 bg-danger-soft/40 shadow-card">
        <CardHeader className="flex flex-row items-center gap-2 p-4 pb-2">
          <AlertTriangle className="h-4 w-4 text-danger" />
          <CardTitle className="text-sm font-semibold text-danger">Overdue</CardTitle>
          {overdue.length > 0 && (
            <span className="ml-auto rounded-full bg-danger/15 px-2 py-0.5 text-[11px] font-semibold text-danger">
              {overdue.length}
            </span>
          )}
        </CardHeader>
        <CardContent className="p-4 pt-0">
          {overdue.length ? (
            <div className="divide-y divide-danger/20">
              {overdue.map((e) => (
                <EventRow key={e.id} event={e} sub={format(new Date(e.start), "d MMM, HH:mm")} />
              ))}
            </div>
          ) : (
            <p className="py-2 text-center text-xs text-success">Nothing overdue — great job.</p>
          )}
        </CardContent>
      </Card>

      {/* Important examinations */}
      <Card className="rounded-xl border-border/70 shadow-card">
        <CardHeader className="flex flex-row items-center gap-2 p-4 pb-2">
          <BookOpenCheck className="h-4 w-4 text-purple" />
          <CardTitle className="text-sm font-semibold">Important examinations</CardTitle>
        </CardHeader>
        <CardContent className="p-4 pt-0">
          {exams.length ? (
            <div className="divide-y divide-border/50">
              {exams.map((e) => (
                <div key={`${e.title}-${e.at}`} className="border-l-2 border-danger py-1.5 pl-2.5 pr-1">
                  <p className="truncate text-xs font-medium text-foreground">{e.title}</p>
                  <p className="text-[10px] text-muted-foreground">
                    {format(new Date(e.at), "EEE d MMM · HH:mm")} · {e.courseCode}
                  </p>
                </div>
              ))}
            </div>
          ) : (
            <p className="py-2 text-center text-xs text-muted-foreground">No examinations scheduled.</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
