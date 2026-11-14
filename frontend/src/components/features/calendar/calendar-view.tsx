"use client";

// Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)

import { useMemo } from "react";
import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import timeGridPlugin from "@fullcalendar/timegrid";
import listPlugin from "@fullcalendar/list";
import interactionPlugin from "@fullcalendar/interaction";
import type { EventInput, EventClickArg, EventDropArg } from "@fullcalendar/core";
import type { DateClickArg } from "@fullcalendar/interaction";
import type { EventType } from "@/types";

// ============================================================
// FullCalendar wrapper — mounted client-side only (the page
// dynamic-imports this file with ssr:false) so the SSR pass
// never touches FullCalendar internals.
// ============================================================

export interface CalendarEventDropPayload {
  id: string;
  title: string;
  type: EventType;
  start: Date;
  end: Date | null;
  /** Revert the visual move — used when the type is not reschedulable. */
  revert: () => void;
}

interface CalendarViewProps {
  events: EventInput[];
  onEventClick: (eventId: string) => void;
  onDateClick: (dateStr: string) => void;
  onEventDrop: (payload: CalendarEventDropPayload) => void;
}

export default function CalendarView({ events, onEventClick, onDateClick, onEventDrop }: CalendarViewProps) {
  const mapped = useMemo(() => events, [events]);

  return (
    <FullCalendar
      plugins={[dayGridPlugin, timeGridPlugin, listPlugin, interactionPlugin]}
      initialView="dayGridMonth"
      headerToolbar={{
        left: "prev,next today",
        center: "title",
        right: "dayGridMonth,timeGridWeek,timeGridDay,listWeek",
      }}
      events={mapped}
      height="auto"
      editable
      eventStartEditable
      eventResizableFromStart={false}
      dayMaxEventRows={4}
      nowIndicator
      allDaySlot={false}
      slotMinTime="07:00:00"
      slotMaxTime="22:00:00"
      eventTimeFormat={{ hour: "2-digit", minute: "2-digit", hour12: false }}
      eventClick={(info: EventClickArg) => {
        info.jsEvent.preventDefault();
        onEventClick(info.event.id);
      }}
      dateClick={(info: DateClickArg) => onDateClick(info.dateStr)}
      eventDrop={(info: EventDropArg) => {
        onEventDrop({
          id: info.event.id,
          title: info.event.title,
          type: (info.event.extendedProps as { type?: EventType }).type ?? "assignment",
          start: info.event.start ?? new Date(),
          end: info.event.end,
          revert: info.revert,
        });
      }}
    />
  );
}
