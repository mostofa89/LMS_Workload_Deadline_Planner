"use client";

// Feature F6 / FR-06 — Unified Deadline Calendar

import Link from "next/link";
import {
  CalendarClock,
  ExternalLink,
  MapPin,
} from "lucide-react";

import { Button } from "@/components/ui/button";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import { StatusBadge } from "@/components/common/badges";
import { useCapabilities } from "@/hooks/use-capabilities";
import { format, isSameDay } from "date-fns";

import type { CalendarEvent } from "@/types";

import {
  STATUS_LABELS,
  STATUS_TONES,
  TYPE_LABELS,
  eventColor,
  eventLink,
  eventHint,
} from "./calendar-utils";

interface EventDetailsDialogProps {
  event: CalendarEvent | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function EventDetailsDialog({
  event,
  open,
  onOpenChange,
}: EventDetailsDialogProps) {
  const { role, can } = useCapabilities();

  if (!event) return null;

  const link = can("calendar.access") ? eventLink(event, role) : null;

  const sameDay =
    event.end &&
    isSameDay(
      new Date(event.start),
      new Date(event.end)
    );

  const time = event.allDay
    ? `${format(event.start, "EEE d MMM yyyy")} · All day`
    : event.end && !sameDay
      ? `${format(event.start, "EEE d MMM, HH:mm")} → ${format(event.end, "EEE d MMM, HH:mm")}`
      : event.end
        ? `${format(event.start, "EEE d MMM")} · ${format(event.start, "HH:mm")}–${format(event.end, "HH:mm")}`
        : format(event.start, "EEE d MMM yyyy · HH:mm");

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="h-2.5 w-2.5 shrink-0 rounded-full"
              style={{
                backgroundColor: eventColor(event),
              }}
            />

            {event.courseCode && (
              <span className="rounded-md bg-muted px-1.5 py-0.5 text-[11px] font-semibold text-foreground/70">
                {event.courseCode}
              </span>
            )}

            <StatusBadge tone="neutral">
              {TYPE_LABELS[event.type]}
            </StatusBadge>

            {event.status && (
              <StatusBadge
                tone={STATUS_TONES[event.status]}
              >
                {STATUS_LABELS[event.status]}
              </StatusBadge>
            )}
          </div>

          <DialogTitle className="pt-1 text-base font-semibold text-foreground">
            {event.title}
          </DialogTitle>

          <DialogDescription className="flex items-center gap-1.5 text-xs">
            <CalendarClock className="h-3.5 w-3.5 text-muted-foreground" />
            {time}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 text-sm">
          {event.location && (
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <MapPin className="h-3.5 w-3.5" />
              {event.location}
            </p>
          )}

          {event.description && (
            <p className="rounded-lg bg-muted/60 p-3 text-xs leading-relaxed text-foreground/70">
              {event.description}
            </p>
          )}

          {link ? (
            <Button
              asChild
              variant="outline"
              className="w-full bg-card"
            >
              <Link href={link}>
                View assessment
                <ExternalLink className="h-3.5 w-3.5" />
              </Link>
            </Button>
          ) : (
            <p className="text-center text-[11px] text-muted-foreground">
              {eventHint(event)}
            </p>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}