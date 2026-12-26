"use client";

// Feature F6 / FR-06 — Unified Deadline Calendar

import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import timeGridPlugin from "@fullcalendar/timegrid";
import listPlugin from "@fullcalendar/list";
import interactionPlugin from "@fullcalendar/interaction";

import type {
  EventInput,
  EventClickArg,
  EventDropArg,
} from "@fullcalendar/core";

import type {
  DateClickArg,
} from "@fullcalendar/interaction";

import type { EventType } from "@/types";

export interface CalendarEventDropPayload {
  id: string;
  title: string;
  type: EventType;
  start: Date;
  end: Date | null;
  revert: () => void;
}

interface CalendarViewProps {
  events: EventInput[];
  editable: boolean;

  onEventClick: (eventId: string) => void;
  onDateClick?: (dateStr: string) => void;

  onEventDrop?: (
    payload: CalendarEventDropPayload
  ) => void;
}

export default function CalendarView({
  events,
  editable,
  onEventClick,
  onDateClick,
  onEventDrop,
}: CalendarViewProps) {
  return (
    <FullCalendar
      plugins={[
        dayGridPlugin,
        timeGridPlugin,
        listPlugin,
        interactionPlugin,
      ]}
      initialView="dayGridMonth"

      headerToolbar={{
        left: "prev,next today",
        center: "title",
        right:
          "dayGridMonth,timeGridWeek,timeGridDay,listWeek",
      }}

      events={events}
      height="auto"

      editable={editable}
      eventStartEditable={editable}
      eventDurationEditable={false}
      eventResizableFromStart={false}

      dayMaxEventRows={4}
      nowIndicator
      allDaySlot={false}
      slotMinTime="07:00:00"
      slotMaxTime="22:00:00"

      eventTimeFormat={{
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }}

      eventClick={(info: EventClickArg) => {
        info.jsEvent.preventDefault();

        onEventClick(info.event.id);
      }}

      dateClick={(info: DateClickArg) => {
        if (!editable) return;

        onDateClick?.(info.dateStr);
      }}

      eventDrop={(info: EventDropArg) => {
        const type = (
          info.event.extendedProps as {
            type?: EventType;
          }
        ).type ?? "assignment";

        if (
          !editable ||
          type !== "study_session"
        ) {
          info.revert();
          return;
        }

        onEventDrop?.({
          id: info.event.id,
          title: info.event.title,
          type,
          start: info.event.start ?? new Date(),
          end: info.event.end,
          revert: info.revert,
        });
      }}
    />
  );
}