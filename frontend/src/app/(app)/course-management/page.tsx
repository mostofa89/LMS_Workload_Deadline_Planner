"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { NewSectionDialog } from "@/components/features/courses/new-section-dialog";
import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { FileUp, LibraryBig, Plus, Trash2, UserPlus, Users } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  api,
  errorMessage,
  type CourseRecord,
  type CourseSection,
  type ImportReport,
  type StaffRow,
} from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { FormDialogActions } from "@/components/common/dialog-actions";
import { PageTransition } from "@/components/common/page-transition";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { isEmail } from "@/lib/utils";

// ============================================================
// Course Management
// ============================================================

function refreshSection(client: ReturnType<typeof useQueryClient>, key: string[]) {
  for (const queryKey of [key, ["courses"], ["course"], ["course-catalog"]]) {
    void client.invalidateQueries({ queryKey });
  }
}

const ADMIN_ROLES = new Set(["admin", "superadmin"]);

const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

// ============================================================
// Weekly Section Schedule
// ============================================================

function SectionSchedule({ section }: { section: CourseSection }) {
  const meetings = [...section.schedule].sort(
    (a, b) =>
      a.weekday - b.weekday ||
      a.start.localeCompare(b.start)
  );

  return (
    <section
      aria-label="Weekly class schedule"
      className="mb-4 rounded-lg border border-border/60 p-3"
    >
      <h3 className="mb-2 text-sm font-medium">
        Weekly class schedule
      </h3>

      {meetings.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          No meetings scheduled.
        </p>
      ) : (
        <ul className="divide-y divide-border/60">
          {meetings.map((meeting, index) => (
            <li
              key={`${meeting.weekday}-${meeting.start}-${index}`}
              className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
            >
              <span className="font-medium">
                {WEEKDAYS[meeting.weekday] ?? "Unknown day"}
              </span>

              <span>
                {meeting.start} – {meeting.end}
              </span>

              <span className="text-muted-foreground">
                {meeting.room || "Room not specified"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// ============================================================
// New Course Dialog
// ============================================================

function NewCourseDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const qc = useQueryClient();

  const depts = useQuery({
    queryKey: ["departments"],
    queryFn: api.getDepartments,
    enabled: open,
  });

  const terms = useQuery({
    queryKey: ["term-records"],
    queryFn: api.getTermRecords,
    enabled: open,
  });

  const [f, setF] = useState({
    department_id: "",
    term_id: "",
    code: "",
    title: "",
    credits: "3",
  });

  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () =>
      api.createCourse({
        ...f,
        code: f.code.trim(),
        title: f.title.trim(),
        credits: Number(f.credits),
      }),

    onSuccess: (c) => {
      toast.success("Course created", {
        description: `${c.code} — add a section next.`,
      });

      qc.invalidateQueries({
        queryKey: ["course-admin"],
      });

      setF({
        department_id: "",
        term_id: "",
        code: "",
        title: "",
        credits: "3",
      });

      onOpenChange(false);
    },

    onError: (e) => setError(errorMessage(e)),
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();

    if (!f.department_id || !f.term_id) {
      return setError("Choose a department and a term.");
    }

    if (
      !terms.isSuccess ||
      !terms.data.some(
        (term) =>
          term.id === f.term_id &&
          term.status !== "archived"
      )
    ) {
      return setError(
        "Choose a term that is available and not archived."
      );
    }

    if (!f.code.trim() || !f.title.trim()) {
      return setError("Enter a course code and title.");
    }

    const n = Number(f.credits);

    if (!Number.isFinite(n) || n < 0 || n > 30) {
      return setError("Credits must be between 0 and 30.");
    }

    setError(null);
    save.mutate();
  };

  const activeTerms = (terms.data ?? []).filter(
    (t) => t.status !== "archived"
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <form onSubmit={submit} noValidate>
          <DialogHeader>
            <DialogTitle>New course</DialogTitle>
            <DialogDescription>
              Courses belong to a department and a term.
            </DialogDescription>
          </DialogHeader>

          <div className="mt-4 grid gap-3">
            <div className="grid gap-1.5">
              <Label className="text-xs">
                Department
              </Label>

              <Select
                value={f.department_id}
                onValueChange={(v) =>
                  setF({ ...f, department_id: v })
                }
              >
                <SelectTrigger
                  className="h-9 text-sm"
                  aria-label="Department"
                >
                  <SelectValue placeholder="Choose…" />
                </SelectTrigger>

                <SelectContent>
                  {(depts.data ?? []).map((d) => (
                    <SelectItem key={d.id} value={d.id}>
                      {d.code} — {d.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="grid gap-1.5">
              <Label className="text-xs">Term</Label>

              <Select
                value={f.term_id}
                onValueChange={(v) =>
                  setF({ ...f, term_id: v })
                }
              >
                <SelectTrigger
                  className="h-9 text-sm"
                  aria-label="Term"
                >
                  <SelectValue placeholder="Choose…" />
                </SelectTrigger>

                <SelectContent>
                  {activeTerms.map((t) => (
                    <SelectItem key={t.id} value={t.id}>
                      {t.name} ({t.code})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div className="grid gap-1.5">
                <Label
                  htmlFor="nc-code"
                  className="text-xs"
                >
                  Code
                </Label>

                <Input
                  id="nc-code"
                  value={f.code}
                  maxLength={20}
                  onChange={(e) =>
                    setF({ ...f, code: e.target.value })
                  }
                  placeholder="CSE471"
                  className="h-9 text-sm"
                />
              </div>

              <div className="col-span-2 grid gap-1.5">
                <Label
                  htmlFor="nc-title"
                  className="text-xs"
                >
                  Title
                </Label>

                <Input
                  id="nc-title"
                  value={f.title}
                  maxLength={200}
                  onChange={(e) =>
                    setF({ ...f, title: e.target.value })
                  }
                  className="h-9 text-sm"
                />
              </div>
            </div>

            <div className="grid gap-1.5">
              <Label
                htmlFor="nc-cr"
                className="text-xs"
              >
                Credits
              </Label>

              <Input
                id="nc-cr"
                type="number"
                min={0}
                max={30}
                step={0.5}
                value={f.credits}
                onChange={(e) =>
                  setF({ ...f, credits: e.target.value })
                }
                className="h-9 w-28 text-sm"
              />
            </div>

            {error && (
              <p role="alert" className="text-xs text-danger">
                {error}
              </p>
            )}
          </div>

          <FormDialogActions
            onCancel={() => onOpenChange(false)}
            disabled={save.isPending}
          >
            {save.isPending ? "Creating…" : "Create course"}
          </FormDialogActions>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ============================================================
// Student Roster
// ============================================================

function RosterTab({
  section,
  readOnly,
}: {
  section: CourseSection;
  readOnly: boolean;
}) {
  const qc = useQueryClient();
  const key = ["roster", section.id];

  const q = useQuery({
    queryKey: key,
    queryFn: () => api.getRoster(section.id),
  });

  const [email, setEmail] = useState("");

  const [removing, setRemoving] = useState<{
    id: string;
    name: string;
  } | null>(null);

  const [report, setReport] = useState<{
    file: File;
    preview: ImportReport;
  } | null>(null);

  const fileRef = useRef<HTMLInputElement>(null);

  const add = useMutation({
    mutationFn: () =>
      api.enrollByEmail(
        section.id,
        email.trim().toLowerCase()
      ),

    onSuccess: () => {
      toast.success("Student enrolled");
      setEmail("");
      refreshSection(qc, key);
    },

    onError: (e) =>
      toast.error("Couldn't enrol", {
        description: errorMessage(e),
      }),
  });

  const drop = useMutation({
    mutationFn: (id: string) =>
      api.dropStudent(section.id, id),

    onSuccess: () => {
      toast.success("Student removed from the section");
      refreshSection(qc, key);
    },

    onError: (e) =>
      toast.error("Couldn't remove", {
        description: errorMessage(e),
      }),

    onSettled: () => setRemoving(null),
  });

  const preview = useMutation({
    mutationFn: (file: File) =>
      api
        .importRoster(section.id, file, true)
        .then((r) => ({
          file,
          preview: r,
        })),

    onSuccess: setReport,

    onError: (e) =>
      toast.error("Couldn't read the file", {
        description: errorMessage(e),
      }),
  });

  const apply = useMutation({
    mutationFn: () =>
      api.importRoster(section.id, report!.file, false),

    onSuccess: (r) => {
      if (r.applied) {
        toast.success("Roster imported", {
          description:
            `${r.enrolled} enrolled, ` +
            `${r.already_enrolled} already enrolled.`,
        });

        setReport(null);
        refreshSection(qc, key);
      } else {
        setReport({
          file: report!.file,
          preview: r,
        });
      }
    },

    onError: (e) =>
      toast.error("Import failed", {
        description: errorMessage(e),
      }),
  });

  const active = (q.data ?? []).filter(
    (r) => r.status === "active"
  );

  return (
    <div className="space-y-3">
      {!readOnly && (
        <>
          <form
            onSubmit={(e) => {
              e.preventDefault();

              if (readOnly) return;

              if (isEmail(email.trim())) {
                add.mutate();
              } else {
                toast.error(
                  "Enter the student's account email."
                );
              }
            }}
            className="flex flex-col gap-2 sm:flex-row"
            aria-label="Enrol a student"
          >
            <Label
              htmlFor="enrol-email"
              className="sr-only"
            >
              Student email
            </Label>

            <Input
              id="enrol-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="student@institution.edu"
              className="h-9 text-sm"
            />

            <Button
              type="submit"
              size="sm"
              className="h-9 gap-1.5 bg-brand text-white hover:bg-brand/90"
              disabled={add.isPending}
            >
              <UserPlus className="h-3.5 w-3.5" />
              Enrol
            </Button>

            <input
              ref={fileRef}
              type="file"
              accept=".csv,text/csv"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];

                if (f) preview.mutate(f);

                e.target.value = "";
              }}
            />

            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-9 gap-1.5 bg-card"
              disabled={preview.isPending}
              onClick={() => fileRef.current?.click()}
            >
              <FileUp className="h-3.5 w-3.5" />
              Import CSV
            </Button>
          </form>

          <p className="text-[11px] text-muted-foreground">
            CSV needs an <code>email</code> column.
            You&apos;ll see a preview before anything is saved.
          </p>

          {report && (
            <div
              role="status"
              className="rounded-lg border border-border/70 bg-muted/40 p-3 text-xs"
            >
              <p className="font-semibold">
                Preview: {report.file.name}
              </p>

              <p className="mt-1">
                {report.preview.total_rows} rows ·{" "}
                {report.preview.enrolled} to enrol ·{" "}
                {report.preview.already_enrolled} already enrolled ·{" "}
                {report.preview.errors.length} problems
              </p>

              {report.preview.errors.length > 0 && (
                <ul className="mt-1 max-h-32 list-disc overflow-y-auto pl-5 text-danger">
                  {report.preview.errors.map((er) => (
                    <li key={er.row}>
                      Row {er.row} ({er.value}): {er.error}
                    </li>
                  ))}
                </ul>
              )}

              <div className="mt-2 flex gap-2">
                <Button
                  size="sm"
                  className="h-7 bg-brand text-[11px] text-white"
                  disabled={
                    apply.isPending ||
                    report.preview.errors.length > 0 ||
                    report.preview.enrolled === 0
                  }
                  onClick={() => apply.mutate()}
                >
                  {apply.isPending
                    ? "Importing…"
                    : "Apply import"}
                </Button>

                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 text-[11px]"
                  onClick={() => setReport(null)}
                >
                  Discard
                </Button>
              </div>

              {report.preview.errors.length > 0 && (
                <p className="mt-1 text-muted-foreground">
                  Fix the rows above and import again;
                  nothing is saved while any row has a problem.
                </p>
              )}
            </div>
          )}
        </>
      )}

      {q.isLoading && (
        <Skeleton className="h-32 w-full" />
      )}

      {q.isError && (
        <p role="alert" className="text-xs text-danger">
          {errorMessage(q.error)}
        </p>
      )}

      {q.data && active.length === 0 && (
        <EmptyState
          icon={Users}
          title="No students yet"
          description={
            readOnly
              ? "There are no active students in this section."
              : "Enrol students by email or import a CSV roster."
          }
        />
      )}

      {active.length > 0 && (
        <ul className="divide-y divide-border/60 rounded-lg border border-border/60">
          {active.map((r) => (
            <li
              key={r.student_id}
              className="flex items-center justify-between gap-2 px-3 py-2"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">
                  {r.full_name}
                </p>

                <p className="truncate text-[11px] text-muted-foreground">
                  {r.email}
                </p>
              </div>

              {!readOnly && (
                <Button
                  size="icon"
                  variant="ghost"
                  className="h-7 w-7 shrink-0 text-danger hover:text-danger"
                  aria-label={`Remove ${r.full_name}`}
                  onClick={() =>
                    setRemoving({
                      id: r.student_id,
                      name: r.full_name,
                    })
                  }
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      <ConfirmDialog
        open={!readOnly && removing !== null}
        onClose={() => setRemoving(null)}
        title={<>Remove {removing?.name}?</>}
        description="They lose access to this section. Their past submissions and grades are kept."
        pending={drop.isPending}
        onConfirm={() => {
          if (!readOnly && removing) {
            drop.mutate(removing.id);
          }
        }}
      >
        {drop.isPending ? "Removing…" : "Remove"}
      </ConfirmDialog>
    </div>
  );
}

// ============================================================
// Teaching Assistant Capabilities
// ============================================================

const TA_CAPS = [
  {
    key: "course.read",
    label: "See the course and roster",
  },
  {
    key: "assessment.read",
    label: "See assessments",
  },
  {
    key: "submission.read",
    label: "See submissions",
  },
  {
    key: "submission.grade",
    label: "Grade submissions",
  },
  {
    key: "discussion.moderate",
    label: "Moderate discussions",
  },
  {
    key: "extension.read",
    label: "See extension requests",
  },
  {
    key: "assessment.create",
    label: "Create assessments",
  },
  {
    key: "assessment.update",
    label: "Edit assessments",
  },
];

// ============================================================
// Staff Management
// ============================================================

function StaffTab({
  section,
  isAdmin,
  readOnly,
}: {
  section: CourseSection;
  isAdmin: boolean;
  readOnly: boolean;
}) {
  const qc = useQueryClient();
  const key = ["section-staff", section.id];

  const q = useQuery({
    queryKey: key,
    queryFn: () => api.getStaff(section.id),
  });

  const [email, setEmail] = useState("");

  const [role, setRole] =
    useState<StaffRow["role_key"]>("teaching_assistant");

  const [caps, setCaps] = useState<string[]>([
    "course.read",
    "assessment.read",
    "submission.read",
  ]);

  const add = useMutation({
    mutationFn: () =>
      api.setStaffByEmail(
        section.id,
        email.trim().toLowerCase(),
        role,
        role === "teaching_assistant" ? caps : null
      ),

    onSuccess: () => {
      toast.success(
        role === "instructor"
          ? "Instructor assigned"
          : "Teaching assistant assigned"
      );

      setEmail("");
      refreshSection(qc, key);
    },

    onError: (e) =>
      toast.error("Couldn't assign", {
        description: errorMessage(e),
      }),
  });

  const remove = useMutation({
    mutationFn: (s: StaffRow) =>
      api.removeStaff(
        section.id,
        s.user_id,
        s.role_key
      ),

    onSuccess: () => {
      toast.success("Removed from the section");
      refreshSection(qc, key);
    },

    onError: (e) =>
      toast.error("Couldn't remove", {
        description: errorMessage(e),
      }),
  });

  return (
    <div className="space-y-3">
      {!readOnly && (
        <form
          onSubmit={(e) => {
            e.preventDefault();

            if (readOnly) return;

            if (isEmail(email.trim())) {
              add.mutate();
            } else {
              toast.error(
                "Enter the staff member's account email."
              );
            }
          }}
          className="grid gap-2 rounded-lg border border-border/60 p-3"
          aria-label="Assign staff"
        >
          <div className="flex flex-col gap-2 sm:flex-row">
            <Label
              htmlFor="staff-email"
              className="sr-only"
            >
              Staff email
            </Label>

            <Input
              id="staff-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="staff@institution.edu"
              className="h-9 text-sm"
            />

            <Select
              value={role}
              onValueChange={(v) =>
                setRole(v as StaffRow["role_key"])
              }
            >
              <SelectTrigger
                className="h-9 text-sm sm:w-48"
                aria-label="Role"
              >
                <SelectValue />
              </SelectTrigger>

              <SelectContent>
                <SelectItem value="teaching_assistant">
                  Teaching assistant
                </SelectItem>

                {isAdmin && (
                  <SelectItem value="instructor">
                    Instructor
                  </SelectItem>
                )}
              </SelectContent>
            </Select>

            <Button
              type="submit"
              size="sm"
              className="h-9 gap-1.5 bg-brand text-white hover:bg-brand/90"
              disabled={add.isPending}
            >
              <UserPlus className="h-3.5 w-3.5" />
              Assign
            </Button>
          </div>

          {role === "teaching_assistant" && (
            <fieldset className="flex flex-wrap gap-x-4 gap-y-1">
              <legend className="mb-1 text-[11px] text-muted-foreground">
                What this TA may do in the section
              </legend>

              {TA_CAPS.map((c) => (
                <label
                  key={c.key}
                  className="flex items-center gap-1.5 text-[11px]"
                >
                  <input
                    type="checkbox"
                    checked={caps.includes(c.key)}
                    onChange={(e) =>
                      setCaps(
                        e.target.checked
                          ? [...caps, c.key]
                          : caps.filter((x) => x !== c.key)
                      )
                    }
                  />

                  {c.label}
                </label>
              ))}
            </fieldset>
          )}

          {!isAdmin && (
            <p className="text-[11px] text-muted-foreground">
              Instructors can add TAs to their own sections;
              administrators assign instructors.
            </p>
          )}
        </form>
      )}

      {q.isLoading && (
        <Skeleton className="h-24 w-full" />
      )}

      {q.isError && (
        <p role="alert" className="text-xs text-danger">
          {errorMessage(q.error)}
        </p>
      )}

      {q.data && q.data.length === 0 && (
        <p className="text-xs text-muted-foreground">
          No staff assigned yet.
        </p>
      )}

      {q.data && q.data.length > 0 && (
        <ul className="divide-y divide-border/60 rounded-lg border border-border/60">
          {q.data.map((s) => (
            <li
              key={`${s.user_id}:${s.role_key}`}
              className="flex items-center justify-between gap-2 px-3 py-2"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">
                  {s.full_name}
                </p>

                <p className="text-[11px] text-muted-foreground">
                  {s.role_key === "instructor"
                    ? "Instructor"
                    : `Teaching assistant${
                        s.granted_capabilities
                          ? ` · ${s.granted_capabilities.length} permissions`
                          : ""
                      }`}
                </p>
              </div>

              {!readOnly && (
                <Button
                  size="icon"
                  variant="ghost"
                  className="h-7 w-7 shrink-0 text-danger hover:text-danger"
                  aria-label={`Remove ${s.full_name}`}
                  disabled={remove.isPending}
                  onClick={() => {
                    if (!readOnly) {
                      remove.mutate(s);
                    }
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ============================================================
// Main Course Management Page
// ============================================================

export default function CourseManagementPage() {
  const { user } = useAuth();

  const isAdmin =
    !!user && ADMIN_ROLES.has(user.role);

  const q = useQuery({
    queryKey: ["course-admin"],
    queryFn: api.listCourses,
  });

  const termRecords = useQuery({
    queryKey: ["term-records"],
    queryFn: api.getTermRecords,
  });

  const [selected, setSelected] =
    useState<string | null>(null);

  const [newCourse, setNewCourse] =
    useState(false);

  const [newSectionFor, setNewSectionFor] =
    useState<CourseRecord | null>(null);

  const sections = useMemo(
    () => (q.data ?? []).flatMap((c) => c.sections),
    [q.data]
  );

  const current =
    sections.find((s) => s.id === selected) ?? null;

  // Task 4.3 — Archived term protection

  function isArchivedCourse(course: CourseRecord) {
    return (
      course.status === "archived" ||
      course.sections.some(
        (section) =>
          section.term_status === "archived"
      ) ||
      (termRecords.data ?? []).some(
        (term) =>
          term.id === course.term_id &&
          term.status === "archived"
      )
    );
  }

  const currentCourse = (q.data ?? []).find(
    (course) => course.id === current?.course_id
  );

  const archived =
    current?.term_status === "archived" ||
    Boolean(
      currentCourse &&
      isArchivedCourse(currentCourse)
    );

  const readOnly =
    archived || !termRecords.isSuccess;

  const dialogCourse = (q.data ?? []).find(
    (course) => course.id === newSectionFor?.id
  );

  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Course management"
        subtitle={
          isAdmin
            ? "Courses, sections, staff and enrolment. Changes are checked and audited by the server."
            : "Rosters and teaching assistants for your sections"
        }
        actions={
          isAdmin && (
            <Button
              size="sm"
              className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90"
              onClick={() => setNewCourse(true)}
            >
              <Plus className="h-3.5 w-3.5" />
              New course
            </Button>
          )
        }
      />

      {q.isError && (
        <p role="alert" className="text-sm text-danger">
          {errorMessage(q.error)}
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <div className="space-y-3">
          {q.isLoading &&
            Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-20 w-full" />
            ))}

          {q.data && q.data.length === 0 && (
            <EmptyState
              icon={LibraryBig}
              title="No courses in your scope"
              description={
                isAdmin
                  ? "Create the first course for a term."
                  : "Ask an administrator to assign you to a section."
              }
            />
          )}

          {(q.data ?? []).map((c) => (
            <div
              key={c.id}
              className="rounded-xl border border-border/70 bg-card p-3 shadow-card"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-foreground">
                    {c.code} · {c.title}
                  </p>

                  <p className="text-[11px] text-muted-foreground">
                    {c.credits} credits · {c.status}
                  </p>
                </div>

                {isAdmin &&
                  termRecords.isSuccess &&
                  !isArchivedCourse(c) && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-7 shrink-0 gap-1 px-2 text-[11px]"
                      onClick={() => setNewSectionFor(c)}
                    >
                      <Plus className="h-3 w-3" />
                      Section
                    </Button>
                  )}
              </div>

              <div className="mt-2 flex flex-wrap gap-1.5">
                {c.sections.length === 0 && (
                  <span className="text-[11px] text-muted-foreground">
                    No sections yet.
                  </span>
                )}

                {c.sections.map((s) => (
                  <Button
                    key={s.id}
                    size="sm"
                    variant={
                      s.id === selected
                        ? "default"
                        : "outline"
                    }
                    aria-pressed={s.id === selected}
                    className={
                      s.id === selected
                        ? "h-7 bg-brand text-[11px] text-white"
                        : "h-7 bg-card text-[11px]"
                    }
                    onClick={() => setSelected(s.id)}
                  >
                    Section {s.code}
                    {isArchivedCourse(c)
                      ? " (archived)"
                      : ""}
                  </Button>
                ))}
              </div>
            </div>
          ))}
        </div>

        <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
          {!current ? (
            <EmptyState
              icon={Users}
              title="Choose a section"
              description="Pick a section on the left to manage its roster and staff."
              className="border-0 bg-transparent"
            />
          ) : (
            <>
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-semibold text-foreground">
                  {current.course_code} · Section{" "}
                  {current.code}
                </h2>

                {readOnly && (
                  <Badge className="bg-muted text-muted-foreground">
                    Read-only
                  </Badge>
                )}
              </div>

              {readOnly && (
                <p
                  role="status"
                  className="mb-3 rounded-lg border border-border p-3 text-xs text-muted-foreground"
                >
                  {archived
                    ? "This term is archived. Student enrolment and staff assignments cannot be modified."
                    : "Term status is unavailable. Editing is temporarily disabled."}
                </p>
              )}

              <SectionSchedule section={current} />

              <Tabs
                defaultValue="roster"
                key={current.id}
              >
                <TabsList>
                  <TabsTrigger
                    value="roster"
                    className="text-xs"
                  >
                    Students
                  </TabsTrigger>

                  <TabsTrigger
                    value="staff"
                    className="text-xs"
                  >
                    Staff
                  </TabsTrigger>
                </TabsList>

                <TabsContent
                  value="roster"
                  className="mt-3"
                >
                  <RosterTab
                    section={current}
                    readOnly={readOnly}
                  />
                </TabsContent>

                <TabsContent
                  value="staff"
                  className="mt-3"
                >
                  <StaffTab
                    section={current}
                    isAdmin={isAdmin}
                    readOnly={readOnly}
                  />
                </TabsContent>
              </Tabs>
            </>
          )}
        </div>
      </div>

      <NewCourseDialog
        open={newCourse}
        onOpenChange={setNewCourse}
      />

      {dialogCourse &&
        termRecords.isSuccess &&
        !isArchivedCourse(dialogCourse) && (
          <NewSectionDialog
            key={dialogCourse.id}
            course={dialogCourse}
            onOpenChange={(open) => {
              if (!open) {
                setNewSectionFor(null);
              }
            }}
          />
        )}
    </PageTransition>
  );
}