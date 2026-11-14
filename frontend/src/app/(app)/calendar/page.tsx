"use client";

// Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)

import { useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { useQuery } from "@tanstack/react-query";
import { CalendarPlus, Download, Filter } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/common/page-header";
import { api, errorMessage } from "@/lib/api";
import { useCapabilities } from "@/hooks/use-capabilities";
import type { CalendarEvent, EventType } from "@/types";
import { AddEventDialog, EVENT_TYPES } from "@/components/features/calendar/add-event-dialog";
import { EventDetailsDialog } from "@/components/features/calendar/event-details-dialog";
import { SummaryPanel } from "@/components/features/calendar/summary-panel";
import { TYPE_COLORS, TYPE_LABELS, eventColor } from "@/components/features/calendar/calendar-utils";
import { CourseSelect } from "@/components/common/course-select";

// FullCalendar touches window APIs during render — mount client-side only.
const CalendarView = dynamic(() => import("@/components/features/calendar/calendar-view"), {
  ssr: false,
  loading: () => (
    <div className="space-y-3 p-4">
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-[420px] w-full rounded-xl" />
    </div>
  ),
});

const STATUSES = ["due_soon", "upcoming", "overdue", "submitted"] as const;

type StatusFilter = "all" | (typeof STATUSES)[number];

export default function CalendarPage() {
  const eventsQuery = useQuery({ queryKey: ["calendar-events"], queryFn: () => api.getCalendarEvents() });
  const coursesQuery = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  // Assessment overlays need assessments.access — the calendar is shared
  // with department_head / registrar, whose JWTs must not call it.
  const { can } = useCapabilities();
  const assessmentsQuery = useQuery({
    queryKey: ["assessments"],
    queryFn: () => api.getAssessments(),
    enabled: can("assessments.access"),
  });

  const [courseFilter, setCourseFilter] = useState<string>("all");
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");

  const [added, setAdded] = useState<CalendarEvent[]>([]);
  const [moved, setMoved] = useState<Record<string, { start: string; end?: string }>>({});

  const [addOpen, setAddOpen] = useState(false);
  const [addDefaultDate, setAddDefaultDate] = useState<string | undefined>(undefined);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const courses = coursesQuery.data ?? [];
  const apiEvents = eventsQuery.data ?? [];

  // Merge server events with locally-added ones and apply reschedule overrides.
  const allEvents = useMemo(() => {
    const base = apiEvents.map((e) => (moved[e.id] ? { ...e, ...moved[e.id] } : e));
    return [...added, ...base];
  }, [apiEvents, added, moved]);

  const filtered = useMemo(
    () =>
      allEvents.filter((e) => {
        if (courseFilter !== "all" && e.courseId !== courseFilter) return false;
        if (typeFilter !== "all" && e.type !== typeFilter) return false;
        if (statusFilter !== "all" && (e.status ?? "upcoming") !== statusFilter) return false;
        return true;
      }),
    [allEvents, courseFilter, typeFilter, statusFilter],
  );

  const selectedEvent = selectedId ? allEvents.find((e) => e.id === selectedId) ?? null : null;

  const fcEvents = useMemo(
    () =>
      filtered.map((e) => ({
        id: e.id,
        title: e.title,
        start: e.start,
        end: e.end,
        allDay: e.allDay ?? false,
        backgroundColor: eventColor(e),
        borderColor: "transparent",
        extendedProps: { type: e.type },
      })),
    [filtered],
  );

  const handleEventDrop = (payload: {
    id: string;
    title: string;
    type: EventType;
    start: Date;
    end: Date | null;
    revert: () => void;
  }) => {
    if (payload.type !== "study_session") {
      payload.revert();
      toast.info("Only study sessions can be rescheduled", {
        description: `"${payload.title}" stays on its scheduled date.`,
      });
      return;
    }
    setMoved((prev) => ({
      ...prev,
      [payload.id]: {
        start: payload.start.toISOString(),
        ...(payload.end ? { end: payload.end.toISOString() } : {}),
      },
    }));
    toast.success("Rescheduled", {
      description: `"${payload.title}" moved to ${payload.start.toLocaleDateString(undefined, {
        weekday: "short",
        day: "numeric",
        month: "short",
      })} ${payload.start.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`,
    });
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Deadline Calendar"
        subtitle="All deadlines, quizzes, examinations and study blocks in one unified view."
        actions={
          <>
            {/* iCalendar file of your deadlines (effective due dates, so approved extensions are included). */}
            {can("planner.access") && <Button
              variant="outline"
              className="bg-card"
              onClick={() => api.downloadCalendarIcs().then(() => toast.success("Calendar file downloaded", { description: "Import deadlines.ics into Google, Outlook or Apple Calendar." })).catch((e) => toast.error("Couldn't export the calendar", { description: errorMessage(e) }))}
            >
              <Download className="h-4 w-4" /> Export .ics
            </Button>}
            <Button
              className="bg-brand text-white hover:bg-brand/90"
              onClick={() => { setAddDefaultDate(undefined); setAddOpen(true); }}
            >
              <CalendarPlus className="h-4 w-4" /> Add event
            </Button>
          </>
        }
      />

      {/* Filters + legend */}
      <Card className="rounded-xl border-border/70 shadow-card">
        <CardContent className="flex flex-wrap items-end gap-3 p-4">
          <div className="grid w-44 gap-1.5">
            <Label className="text-xs text-muted-foreground">Course</Label>
            <CourseSelect value={courseFilter} onValueChange={setCourseFilter} courses={courses} allOption triggerClassName="w-full bg-card" />
          </div>

          <div className="grid w-44 gap-1.5">
            <Label className="text-xs text-muted-foreground">Event type</Label>
            <Select value={typeFilter} onValueChange={setTypeFilter}>
              <SelectTrigger className="w-full bg-card"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All types</SelectItem>
                {EVENT_TYPES.map((t) => (
                  <SelectItem key={t} value={t}>{TYPE_LABELS[t]}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="grid w-40 gap-1.5">
            <Label className="text-xs text-muted-foreground">Status</Label>
            <Select value={statusFilter} onValueChange={(v) => setStatusFilter(v as StatusFilter)}>
              <SelectTrigger className="w-full bg-card"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All statuses</SelectItem>
                {STATUSES.map((s) => (
                  <SelectItem key={s} value={s}>
                    {s === "due_soon" ? "Due soon" : s === "upcoming" ? "Upcoming" : s === "overdue" ? "Overdue" : "Submitted"}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="ml-auto flex flex-wrap items-center gap-3 pb-1.5">
            <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
              <Filter className="h-3 w-3" /> {filtered.length} of {allEvents.length} events
            </span>
            {EVENT_TYPES.map((t) => (
              <span key={t} className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: t === "assignment" ? "#1A56DB" : TYPE_COLORS[t] }}
                />
                {TYPE_LABELS[t]}
              </span>
            ))}
          </div>
        </CardContent>
      </Card>

      {/* Calendar + summary rail */}
      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="rounded-xl border-border/70 shadow-card xl:col-span-2">
          <CardContent className="p-3 md:p-4">
            {eventsQuery.isLoading ? (
              <div className="space-y-3 p-2">
                <Skeleton className="h-8 w-56" />
                <Skeleton className="h-[420px] w-full rounded-xl" />
              </div>
            ) : (
              <CalendarView
                events={fcEvents}
                onEventClick={setSelectedId}
                onDateClick={(dateStr) => { setAddDefaultDate(dateStr); setAddOpen(true); }}
                onEventDrop={handleEventDrop}
              />
            )}
          </CardContent>
        </Card>

        <div className="xl:col-span-1">
          {eventsQuery.isLoading || (can("assessments.access") && assessmentsQuery.isLoading) ? (
            <div className="space-y-4">
              {[0, 1, 2].map((i) => <Skeleton key={i} className="h-32 w-full rounded-xl" />)}
            </div>
          ) : (
            <SummaryPanel events={allEvents} assessments={can("assessments.access") ? assessmentsQuery.data ?? [] : []} />
          )}
        </div>
      </div>

      <AddEventDialog
        open={addOpen}
        onOpenChange={setAddOpen}
        courses={courses}
        defaultDate={addDefaultDate}
        onCreate={(ev) => setAdded((prev) => [ev, ...prev])}
      />
      <EventDetailsDialog
        event={selectedEvent}
        open={selectedId !== null}
        onOpenChange={(o) => { if (!o) setSelectedId(null); }}
      />
    </div>
  );
}

