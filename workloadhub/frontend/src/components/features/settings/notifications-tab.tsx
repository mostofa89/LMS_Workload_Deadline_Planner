"use client";

// Feature F3 / FR-03 — Profile and Notification Preferences

import { toast } from "sonner";
import { BellRing, Moon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";

import { errorMessage, type Preferences } from "@/lib/api";
import { usePreferencesDraft } from "@/lib/use-preferences";

// Notification event options
const EVENTS = [
  {
    key: "reminder",
    label: "Deadline reminders",
    description: "Before assessments are due",
  },
  {
    key: "assessment_published",
    label: "New assessments",
    description: "When an instructor publishes work",
  },
  {
    key: "assessment_rescheduled",
    label: "Deadline changes",
    description: "When a due date moves",
  },
  {
    key: "extension_decision",
    label: "Extension decisions",
    description: "Approvals, rejections and counter-offers",
  },
  {
    key: "grade_posted",
    label: "Grades",
    description: "When a grade is published",
  },
  {
    key: "announcement",
    label: "Announcements",
    description: "Course announcements",
  },
  {
    key: "mention",
    label: "Mentions",
    description: "When someone mentions you in a discussion",
  },
  {
    key: "ticket_update",
    label: "Support tickets",
    description: "Replies and status changes",
  },
];

// Validate 24-hour time format
const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$/;

export function NotificationsTab() {
  const { q, draft, prefs, setDraft, save } =
    usePreferencesDraft({
      onSaved: () =>
        toast.success("Notification settings saved"),

      onError: (e) =>
        toast.error("Couldn't save", {
          description: errorMessage(e),
        }),
    });

  // Loading state
  if (q.isLoading) {
    return <Skeleton className="h-64 w-full" />;
  }

  // Error state
  if (q.isError || !prefs) {
    return (
      <p role="alert" className="text-sm text-danger">
        {errorMessage(q.error, "Couldn't load your settings.")}
      </p>
    );
  }

  // Preserve existing preferences while editing
  const set = (patch: Partial<Preferences>) => {
    setDraft({ ...prefs, ...patch });
  };

  const start = prefs.quiet_hours_start;
  const end = prefs.quiet_hours_end;

  // Keep incomplete quiet-hour settings visible for correction
  const quiet = start !== null || end !== null;

  // Quiet hours validation
  let quietError: string | null = null;

  if (quiet) {
    if (
      !start ||
      !end ||
      !TIME_PATTERN.test(start) ||
      !TIME_PATTERN.test(end)
    ) {
      quietError = "Enter both quiet hours times.";
    } else if (start === end) {
      quietError = "Start and end times must be different.";
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_320px]">

      {/* Notification event preferences */}
      <Card className="shadow-card">
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-sm text-foreground">
            <BellRing className="h-4 w-4 text-brand" />
            What to tell me about
          </CardTitle>
        </CardHeader>

        <CardContent className="space-y-3">
          {EVENTS.map((event) => (
            <div
              key={event.key}
              className="flex items-start justify-between gap-3"
            >
              <div>
                <Label
                  htmlFor={`ev-${event.key}`}
                  className="text-xs font-medium"
                >
                  {event.label}
                </Label>

                <p className="text-[11px] text-muted-foreground">
                  {event.description}
                </p>
              </div>

              <Switch
                id={`ev-${event.key}`}
                checked={prefs.events[event.key] !== false}
                disabled={save.isPending}
                onCheckedChange={(value) =>
                  set({
                    events: {
                      ...prefs.events,
                      [event.key]: value,
                    },
                  })
                }
              />
            </div>
          ))}
        </CardContent>
      </Card>

      <div className="space-y-4">

        {/* Notification channels */}
        <Card className="shadow-card">
          <CardHeader className="pb-3">
            <CardTitle className="text-sm text-foreground">
              Channels
            </CardTitle>
          </CardHeader>

          <CardContent className="space-y-3 text-xs">

            <div className="flex items-center justify-between">
              <span>In the app</span>
              <span className="text-muted-foreground">
                always on
              </span>
            </div>

            <div className="flex items-center justify-between">
              <Label htmlFor="ch-email" className="text-xs">
                Email
              </Label>

              <Switch
                id="ch-email"
                checked={prefs.channels.email}
                disabled={save.isPending}
                onCheckedChange={(value) =>
                  set({
                    channels: {
                      ...prefs.channels,
                      email: value,
                    },
                  })
                }
              />
            </div>

            {/* Digest frequency */}
            <div className="flex items-center justify-between gap-2">
              <Label htmlFor="notification-digest" className="text-xs">
                Digest
              </Label>

              <select
                id="notification-digest"
                aria-label="Digest"
                className="rounded-md border border-border bg-card px-2 py-1 text-xs"
                value={prefs.digest}
                disabled={save.isPending}
                onChange={(e) =>
                  set({
                    digest: e.target.value as Preferences["digest"],
                  })
                }
              >
                <option value="none">None</option>
                <option value="daily">Daily</option>
                <option value="weekly">Weekly</option>
              </select>
            </div>

          </CardContent>
        </Card>

        {/* Quiet hours */}
        <Card className="shadow-card">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-sm text-foreground">
              <Moon className="h-4 w-4 text-brand" />
              Quiet hours
            </CardTitle>
          </CardHeader>

          <CardContent className="space-y-3 text-xs">

            <div className="flex items-center justify-between">
              <Label htmlFor="quiet" className="text-xs">
                Hold emails overnight
              </Label>

              <Switch
                id="quiet"
                checked={quiet}
                disabled={save.isPending}
                onCheckedChange={(enabled) =>
                  set(
                    enabled
                      ? {
                          quiet_hours_start: "22:00",
                          quiet_hours_end: "07:00",
                        }
                      : {
                          quiet_hours_start: null,
                          quiet_hours_end: null,
                        }
                  )
                }
              />
            </div>

            {quiet && (
              <>
                <div className="flex items-center gap-2">

                  <Input
                    type="time"
                    aria-label="Quiet hours start"
                    value={start ?? ""}
                    disabled={save.isPending}
                    aria-invalid={Boolean(quietError)}
                    aria-describedby={
                      quietError ? "quiet-hours-error" : undefined
                    }
                    onChange={(e) =>
                      set({
                        quiet_hours_start: e.target.value,
                      })
                    }
                    className="bg-card"
                  />

                  <span>to</span>

                  <Input
                    type="time"
                    aria-label="Quiet hours end"
                    value={end ?? ""}
                    disabled={save.isPending}
                    aria-invalid={Boolean(quietError)}
                    aria-describedby={
                      quietError ? "quiet-hours-error" : undefined
                    }
                    onChange={(e) =>
                      set({
                        quiet_hours_end: e.target.value,
                      })
                    }
                    className="bg-card"
                  />

                </div>

                {quietError && (
                  <p
                    id="quiet-hours-error"
                    className="text-xs text-destructive"
                  >
                    {quietError}
                  </p>
                )}
              </>
            )}

          </CardContent>
        </Card>

        {/* Save button */}
        <Button
          className="w-full bg-brand text-white"
          disabled={
            !draft ||
            Boolean(quietError) ||
            save.isPending
          }
          onClick={() => {
            if (draft && !quietError) {
              save.mutate(draft);
            }
          }}
        >
          {save.isPending
            ? "Saving…"
            : "Save notification settings"}
        </Button>

      </div>
    </div>
  );
}