"use client";

// Feature F6 / FR-06 — Unified Deadline Calendar

import { useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { useQuery } from "@tanstack/react-query";
import { CalendarPlus, Download, Filter } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/common/page-header";
import { api, errorMessage } from "@/lib/api";
import { useCapabilities } from "@/hooks/use-capabilities";
import { useAuth } from "@/contexts/auth-context";

import type {
  CalendarEvent,
  EventType,
  Role,
} from "@/types";

import {
  AddEventDialog,
  EVENT_TYPES,
} from "@/components/features/calendar/add-event-dialog";

import { EventDetailsDialog } from "@/components/features/calendar/event-details-dialog";
import { SummaryPanel } from "@/components/features/calendar/summary-panel";

import {
  TYPE_COLORS,
  TYPE_LABELS,
  eventColor,
  filterCalendarEvents,
  canEditPersonalCalendar,
  calendarQueryKey,
} from "@/components/features/calendar/calendar-utils";

import { CourseSelect } from "@/components/common/course-select";

const CalendarView = dynamic(
  () => import("@/components/features/calendar/calendar-view"),
  {
    ssr: false,
    loading: () => (
      <div className="space-y-3 p-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-[420px] w-full rounded-xl" />
      </div>
    ),
  }
);

const STATUSES = [
  "due_soon",
  "upcoming",
  "overdue",
  "submitted",
] as const;

type StatusFilter = "all" | (typeof STATUSES)[number];

// ============================================================
// Isolate the calendar workspace for each signed-in user
// ============================================================

export default function CalendarPage() {
  const { user } = useAuth();

  if (!user) return null;

  return (
    <CalendarWorkspace
      key={`${user.id}:${user.role}`}
      userId={user.id}
      role={user.role}
    />
  );
}

function CalendarWorkspace({
  userId,
  role,
}: {
  userId: string;
  role: Role;
}) {
  const { can } = useCapabilities();

  const canEditCalendar = canEditPersonalCalendar(
    role,
    can("planner.access")
  );

  const isGuardian = role === "parent";

  const showAssessments =
    !isGuardian && can("assessments.access");

  // Each user's data uses a separate query cache.

  const eventsQuery = useQuery({
    queryKey: calendarQueryKey(
      "calendar-events",
      userId,
      role
    ),
    queryFn: () => api.getCalendarEvents(),
    refetchOnMount: "always",
  });

  const coursesQuery = useQuery({
    queryKey: calendarQueryKey(
      "courses",
      userId,
      role
    ),
    queryFn: () => api.getCourses(),
    enabled: !isGuardian && can("courses.access"),
  });

  const assessmentsQuery = useQuery({
    queryKey: calendarQueryKey(
      "assessments",
      userId,
      role
    ),
    queryFn: () => api.getAssessments(),
    enabled: showAssessments,
  });

  // ============================================================
  // Calendar state
  // ============================================================

  const [courseFilter, setCourseFilter] =
    useState<string>("all");

  const [typeFilter, setTypeFilter] =
    useState<string>("all");

  const [statusFilter, setStatusFilter] =
    useState<StatusFilter>("all");

  const [added, setAdded] =
    useState<CalendarEvent[]>([]);

  const [moved, setMoved] = useState<
    Record<string, { start: string; end?: string }>
  >({});

  const [addOpen, setAddOpen] =
    useState(false);

  const [addDefaultDate, setAddDefaultDate] =
    useState<string | undefined>(undefined);

  const [selectedId, setSelectedId] =
    useState<string | null>(null);

  const courses = useMemo(
    () => coursesQuery.data ?? [],
    [coursesQuery.data]
  );

  const apiEvents = useMemo(
    () => eventsQuery.data ?? [],
    [eventsQuery.data]
  );

  // Guardians and other read-only roles only receive
  // server-provided events.

  const allEvents = useMemo(() => {
    if (!canEditCalendar) {
      return apiEvents;
    }

    const base = apiEvents.map((event) =>
      moved[event.id]
        ? { ...event, ...moved[event.id] }
        : event
    );

    return [...added, ...base];
  }, [apiEvents, added, moved, canEditCalendar]);

  // Include course options from visible calendar events.
  // This allows guardians to filter shared deadlines
  // without requesting the student's full course records.

  const filterCourses = useMemo(() => {
    const options = new Map<
      string,
      {
        id: string;
        code: string;
        name: string;
      }
    >();

    for (const course of courses) {
      options.set(course.id, {
        id: course.id,
        code: course.code,
        name: course.name,
      });
    }

    for (const event of allEvents) {
      if (
        event.courseId &&
        event.courseCode &&
        !options.has(event.courseId)
      ) {
        options.set(event.courseId, {
          id: event.courseId,
          code: event.courseCode,
          name: "Calendar events",
        });
      }
    }

    return Array.from(options.values());
  }, [courses, allEvents]);

  // ============================================================
  // Calendar filters
  // ============================================================

  const filtered = useMemo(
    () =>
      filterCalendarEvents(allEvents, {
        courseId: courseFilter,
        type: typeFilter,
        status: statusFilter,
      }),
    [allEvents, courseFilter, typeFilter, statusFilter]
  );

  const filtersActive =
    courseFilter !== "all" ||
    typeFilter !== "all" ||
    statusFilter !== "all";

  const resetFilters = () => {
    setCourseFilter("all");
    setTypeFilter("all");
    setStatusFilter("all");
  };

  const selectedEvent = selectedId
    ? allEvents.find(
        (event) => event.id === selectedId
      ) ?? null
    : null;

  // ============================================================
  // FullCalendar event mapping
  // ============================================================

  const fcEvents = useMemo(
    () =>
      filtered.map((event) => ({
        id: event.id,
        title: event.title,
        start: event.start,
        end: event.end,
        allDay: event.allDay ?? false,
        backgroundColor: eventColor(event),
        borderColor: "transparent",

        startEditable:
          canEditCalendar &&
          event.type === "study_session",

        durationEditable: false,

        extendedProps: {
          type: event.type,
        },
      })),
    [filtered, canEditCalendar]
  );

  const handleEventDrop = (payload: {
    id: string;
    title: string;
    type: EventType;
    start: Date;
    end: Date | null;
    revert: () => void;
  }) => {
    if (
      !canEditCalendar ||
      payload.type !== "study_session"
    ) {
      payload.revert();

      toast.info(
        "Only personal study sessions can be rescheduled"
      );

      return;
    }

    setMoved((previous) => ({
      ...previous,

      [payload.id]: {
        start: payload.start.toISOString(),

        ...(payload.end
          ? { end: payload.end.toISOString() }
          : {}),
      },
    }));

    toast.success("Rescheduled in this view");
  };

  // ============================================================
  // Calendar page
  // ============================================================

  return (
    <div className="space-y-4">
      <PageHeader
        title="Deadline Calendar"
        subtitle={
          isGuardian
            ? "View deadlines shared with you by your linked student. This calendar is read-only."
            : "All deadlines, quizzes, examinations and study blocks in one unified view."
        }
        actions={
          <>
            {can("planner.access") && (
              <Button
                variant="outline"
                className="bg-card"
                onClick={() =>
                  api
                    .downloadCalendarIcs()
                    .then(() =>
                      toast.success(
                        "Calendar file downloaded",
                        {
                          description:
                            "Import deadlines.ics into Google, Outlook or Apple Calendar.",
                        }
                      )
                    )
                    .catch((error) =>
                      toast.error(
                        "Couldn't export the calendar",
                        {
                          description:
                            errorMessage(error),
                        }
                      )
                    )
                }
              >
                <Download className="h-4 w-4" />
                Export .ics
              </Button>
            )}

            {canEditCalendar && (
              <Button
                className="bg-brand text-white hover:bg-brand/90"
                onClick={() => {
                  setAddDefaultDate(undefined);
                  setAddOpen(true);
                }}
              >
                <CalendarPlus className="h-4 w-4" />
                Add event
              </Button>
            )}
          </>
        }
      />

      {isGuardian && (
        <div
          role="status"
          className="rounded-lg border border-border bg-muted/40 p-3 text-xs text-muted-foreground"
        >
          Read-only calendar. Only deadlines shared
          with you by your linked student are displayed.
        </div>
      )}

      <Card className="rounded-xl border-border/70 shadow-card">
        <CardContent className="flex flex-wrap items-end gap-3 p-4">
          <div className="grid w-44 gap-1.5">
            <Label className="text-xs text-muted-foreground">
              Course
            </Label>

            <CourseSelect
              value={courseFilter}
              onValueChange={setCourseFilter}
              courses={filterCourses}
              allOption
              ariaLabel="Filter by course"
              triggerClassName="w-full bg-card"
            />
          </div>

          <div className="grid w-44 gap-1.5">
            <Label className="text-xs text-muted-foreground">
              Event type
            </Label>

            <Select
              value={typeFilter}
              onValueChange={setTypeFilter}
            >
              <SelectTrigger
                className="w-full bg-card"
                aria-label="Filter by event type"
              >
                <SelectValue />
              </SelectTrigger>

              <SelectContent>
                <SelectItem value="all">
                  All types
                </SelectItem>

                {EVENT_TYPES.map((type) => (
                  <SelectItem
                    key={type}
                    value={type}
                  >
                    {TYPE_LABELS[type]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="grid w-40 gap-1.5">
            <Label className="text-xs text-muted-foreground">
              Status
            </Label>

            <Select
              value={statusFilter}
              onValueChange={(value) =>
                setStatusFilter(value as StatusFilter)
              }
            >
              <SelectTrigger
                className="w-full bg-card"
                aria-label="Filter by status"
              >
                <SelectValue />
              </SelectTrigger>

              <SelectContent>
                <SelectItem value="all">
                  All statuses
                </SelectItem>

                {STATUSES.map((status) => (
                  <SelectItem
                    key={status}
                    value={status}
                  >
                    {status === "due_soon"
                      ? "Due soon"
                      : status === "upcoming"
                        ? "Upcoming"
                        : status === "overdue"
                          ? "Overdue"
                          : "Submitted"}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {filtersActive && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={resetFilters}
              className="bg-card"
            >
              Reset filters
            </Button>
          )}

          <div className="ml-auto flex flex-wrap items-center gap-3 pb-1.5">
            <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
              <Filter className="h-3 w-3" />

              {filtered.length} of{" "}
              {allEvents.length} events
            </span>

            {EVENT_TYPES.map((type) => (
              <span
                key={type}
                className="flex items-center gap-1.5 text-[11px] text-muted-foreground"
              >
                <span
                  className="h-2 w-2 rounded-full"
                  style={{
                    backgroundColor:
                      TYPE_COLORS[type],
                  }}
                />

                {TYPE_LABELS[type]}
              </span>
            ))}
          </div>
        </CardContent>
      </Card>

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
                editable={canEditCalendar}
                onEventClick={setSelectedId}
                onDateClick={(dateStr) => {
                  if (!canEditCalendar) return;

                  setAddDefaultDate(dateStr);
                  setAddOpen(true);
                }}
                onEventDrop={handleEventDrop}
              />
            )}
          </CardContent>
        </Card>

        <div className="xl:col-span-1">
          {eventsQuery.isLoading ||
          (!filtersActive &&
            showAssessments &&
            assessmentsQuery.isLoading) ? (
            <div className="space-y-4">
              {[0, 1, 2].map((index) => (
                <Skeleton
                  key={index}
                  className="h-32 w-full rounded-xl"
                />
              ))}
            </div>
          ) : (
            <SummaryPanel
              events={filtered}
              assessments={
                !filtersActive && showAssessments
                  ? assessmentsQuery.data ?? []
                  : []
              }
            />
          )}
        </div>
      </div>

      {canEditCalendar && (
        <AddEventDialog
          open={addOpen}
          onOpenChange={setAddOpen}
          courses={courses}
          defaultDate={addDefaultDate}
          onCreate={(event) => {
            if (!canEditCalendar) return;

            setAdded((previous) => [
              event,
              ...previous,
            ]);
          }}
        />
      )}

      <EventDetailsDialog
        event={selectedEvent}
        open={selectedId !== null}
        onOpenChange={(open) => {
          if (!open) {
            setSelectedId(null);
          }
        }}
      />
    </div>
  );
}