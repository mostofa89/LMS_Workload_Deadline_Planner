"use client";

// Feature F04 — Section creation and meeting schedules

import { useRef, useState, type FormEvent } from "react";
import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import {
  FormDialogActions,
} from "@/components/common/dialog-actions";

import {
  api,
  errorMessage,
  type CourseRecord,
  type CourseSection,
} from "@/lib/api";

const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$/;

type Meeting = CourseSection["schedule"][number];

type DraftMeeting = Meeting & {
  id: number;
};

interface NewSectionDialogProps {
  course: CourseRecord;
  onOpenChange: (open: boolean) => void;
}

export function NewSectionDialog({
  course,
  onOpenChange,
}: NewSectionDialogProps) {
  const qc = useQueryClient();

  const cohorts = useQuery({
    queryKey: ["cohorts"],
    queryFn: api.getCohorts,
  });

  const [code, setCode] = useState("");
  const [cohort, setCohort] = useState("none");
  const [meetings, setMeetings] = useState<DraftMeeting[]>([]);
  const [error, setError] = useState<string | null>(null);

  const nextMeetingId = useRef(1);

  // Add a weekly class meeting
  function addMeeting() {
    const id = nextMeetingId.current++;

    setMeetings((current) => [
      ...current,
      {
        id,
        weekday: 0,
        start: "09:00",
        end: "10:30",
        room: "",
      },
    ]);

    setError(null);
  }

  // Update an existing meeting
  function updateMeeting(
    id: number,
    changes: Partial<Meeting>
  ) {
    setMeetings((current) =>
      current.map((meeting) =>
        meeting.id === id
          ? { ...meeting, ...changes }
          : meeting
      )
    );

    setError(null);
  }

  // Remove a meeting
  function removeMeeting(id: number) {
    setMeetings((current) =>
      current.filter((meeting) => meeting.id !== id)
    );

    setError(null);
  }

  // Create the section through the backend API
  const save = useMutation({
    mutationFn: (body: {
      code: string;
      cohort_id: string | null;
      schedule: CourseSection["schedule"];
    }) => api.createSection(course.id, body),

    onSuccess: () => {
      toast.success("Section created");

      qc.invalidateQueries({ queryKey: ["course-catalog"] });
      qc.invalidateQueries({
        queryKey: ["course-admin"],
      });

      onOpenChange(false);
    },

    onError: (e) => {
      setError(errorMessage(e));
    },
  });

  function close() {
    if (!save.isPending) {
      onOpenChange(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const sectionCode = code.trim();

    if (!sectionCode || sectionCode.length > 20) {
      setError("Enter a section code of 1 to 20 characters.");
      return;
    }

    // Validate all scheduled meetings
    for (const [index, meeting] of meetings.entries()) {
      if (
        !Number.isInteger(meeting.weekday) ||
        meeting.weekday < 0 ||
        meeting.weekday > 6
      ) {
        setError(`Meeting ${index + 1}: Choose a valid weekday.`);
        return;
      }

      if (
        !TIME_PATTERN.test(meeting.start) ||
        !TIME_PATTERN.test(meeting.end)
      ) {
        setError(`Meeting ${index + 1}: Enter valid times.`);
        return;
      }

      if (meeting.start >= meeting.end) {
        setError(
          `Meeting ${index + 1}: End time must be after start time.`
        );
        return;
      }

      if (Array.from(meeting.room.trim()).length > 60) {
        setError(
          `Meeting ${index + 1}: Classroom cannot exceed 60 characters.`
        );
        return;
      }
    }

    // Do not send temporary frontend IDs to the backend
    const schedule = meetings.map((meeting) => ({
      weekday: meeting.weekday,
      start: meeting.start,
      end: meeting.end,
      room: meeting.room.trim(),
    }));

    setError(null);

    save.mutate({
      code: sectionCode,
      cohort_id: cohort === "none" ? null : cohort,
      schedule,
    });
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <form onSubmit={submit} noValidate>

          <DialogHeader>
            <DialogTitle>
              New section · {course.code}
            </DialogTitle>

            <DialogDescription>
              Create a section and optionally add its weekly
              class meetings.
            </DialogDescription>
          </DialogHeader>

          <div className="mt-4 grid gap-4">

            {/* Section code */}
            <div className="grid gap-1.5">
              <Label htmlFor="ns-code">
                Section code
              </Label>

              <Input
                id="ns-code"
                value={code}
                maxLength={20}
                placeholder="02"
                disabled={save.isPending}
                onChange={(e) => {
                  setCode(e.target.value);
                  setError(null);
                }}
              />
            </div>

            {/* Cohort selection */}
            <div className="grid gap-1.5">
              <Label htmlFor="ns-cohort">
                Cohort (optional)
              </Label>

              <Select
                value={cohort}
                disabled={save.isPending}
                onValueChange={setCohort}
              >
                <SelectTrigger
                  id="ns-cohort"
                  aria-label="Cohort"
                >
                  <SelectValue />
                </SelectTrigger>

                <SelectContent>
                  <SelectItem value="none">
                    No cohort
                  </SelectItem>

                  {(cohorts.data ?? []).map((c) => (
                    <SelectItem key={c.id} value={c.id}>
                      {c.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {/* Weekly schedule */}
            <div className="space-y-3">

              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-medium">
                  Weekly class schedule
                </h3>

                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={save.isPending}
                  onClick={addMeeting}
                >
                  <Plus className="h-4 w-4" />
                  Add meeting
                </Button>
              </div>

              {meetings.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No meetings scheduled. You can create a
                  section without a schedule.
                </p>
              )}

              {meetings.map((meeting, index) => (
                <fieldset
                  key={meeting.id}
                  className="rounded-lg border border-border p-3"
                  disabled={save.isPending}
                >
                  <legend className="px-1 text-xs font-medium">
                    Meeting {index + 1}
                  </legend>

                  <div className="mb-2 flex justify-end">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      aria-label={`Remove meeting ${index + 1}`}
                      onClick={() => removeMeeting(meeting.id)}
                    >
                      <Trash2 className="h-4 w-4 text-destructive" />
                    </Button>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">

                    {/* Weekday */}
                    <div className="grid gap-1.5">
                      <Label htmlFor={`day-${meeting.id}`}>
                        Weekday
                      </Label>

                      <select
                        id={`day-${meeting.id}`}
                        value={meeting.weekday}
                        className="h-9 rounded-md border border-border bg-card px-2 text-sm"
                        onChange={(e) =>
                          updateMeeting(meeting.id, {
                            weekday: Number(e.target.value),
                          })
                        }
                      >
                        {WEEKDAYS.map((day, value) => (
                          <option key={day} value={value}>
                            {day}
                          </option>
                        ))}
                      </select>
                    </div>

                    {/* Classroom */}
                    <div className="grid gap-1.5">
                      <Label htmlFor={`room-${meeting.id}`}>
                        Classroom
                      </Label>

                      <Input
                        id={`room-${meeting.id}`}
                        value={meeting.room}
                        maxLength={60}
                        placeholder="R101"
                        onChange={(e) =>
                          updateMeeting(meeting.id, {
                            room: e.target.value,
                          })
                        }
                      />
                    </div>

                    {/* Start time */}
                    <div className="grid gap-1.5">
                      <Label htmlFor={`start-${meeting.id}`}>
                        Start time
                      </Label>

                      <Input
                        id={`start-${meeting.id}`}
                        type="time"
                        value={meeting.start}
                        onChange={(e) =>
                          updateMeeting(meeting.id, {
                            start: e.target.value,
                          })
                        }
                      />
                    </div>

                    {/* End time */}
                    <div className="grid gap-1.5">
                      <Label htmlFor={`end-${meeting.id}`}>
                        End time
                      </Label>

                      <Input
                        id={`end-${meeting.id}`}
                        type="time"
                        value={meeting.end}
                        onChange={(e) =>
                          updateMeeting(meeting.id, {
                            end: e.target.value,
                          })
                        }
                      />
                    </div>

                  </div>
                </fieldset>
              ))}
            </div>

            {/* Validation and API errors */}
            {error && (
              <p role="alert" className="text-xs text-destructive">
                {error}
              </p>
            )}

          </div>

          <FormDialogActions
            onCancel={close}
            disabled={save.isPending}
          >
            {save.isPending
              ? "Creating…"
              : "Create section"}
          </FormDialogActions>

        </form>
      </DialogContent>
    </Dialog>
  );
}