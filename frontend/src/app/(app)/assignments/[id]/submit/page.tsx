"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
// Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  CheckCircle2,
  ChevronLeft,
  FileText,
  FileUp,
  ListChecks,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { SectionTitle } from "@/components/common/page-header";
import { StatCardSkeleton } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";
import { formatDateTime, CardSection, useAssignment } from "@/components/features/assignments/shared";
import { SubmissionHistory } from "@/components/features/assignments/submission-history";
import type { Assignment } from "@/types";

// ============================================================
// /assignments/[id]/submit — drag & drop upload simulation,
// notes textarea, instruction checklist and submission flow.
// ============================================================

const MAX_NOTE = 600;
const ACCEPTED_HINT = ".pdf, .zip, .ipynb accepted (simulated upload)";

type FileChip = { name: string; size: string; file: File };
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

export default function SubmitAssignmentPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);

  const { assignment, isLoading, submissions, subsLoading } = useAssignment(id);

  const assignmentSubmissions = useMemo(
    () => (submissions ?? []).filter((s) => s.assignmentId === id),
    [submissions, id],
  );

  // ---- file (uploaded to the server when you submit) ----
  const [files, setFiles] = useState<FileChip[]>([]);
  const [dragActive, setDragActive] = useState(false);
  const [note, setNote] = useState("");
  const [checkedSteps, setCheckedSteps] = useState<number[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState<{ fileName: string; at: string; onTime: boolean } | null>(null);

  const addFiles = useCallback((incoming: FileList | null) => {
    if (!incoming || incoming.length === 0) return;
    const f = incoming[0];
    if (f.size > MAX_UPLOAD_BYTES) {
      setError("That file is larger than 10 MB.");
      return;
    }
    setFiles([{
      name: f.name,
      size: f.size > 1024 * 1024 ? `${(f.size / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(f.size / 1024))} KB`,
      file: f,
    }]);
    setError(null);
  }, []);

  const removeFile = (index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index));
  };

  // ---- submit mutation ----
  const submitMutation = useMutation({
    mutationFn: () => api.submitAssignment(id, files[0]?.file ?? null, note.trim()),
    onSuccess: (sub) => {
      setSubmitted({ fileName: sub.fileName, at: sub.submittedAt, onTime: sub.onTime });
      toast.success("Submission received", { description: `“${sub.fileName}” was submitted successfully.` });
      queryClient.invalidateQueries({ queryKey: ["assignments"] });
      queryClient.invalidateQueries({ queryKey: ["assignment", id] });
      queryClient.invalidateQueries({ queryKey: ["submissions"] });
    },
    onError: (e) => {
      const msg = errorMessage(e, "Please try again in a moment.");
      setError(msg);
      toast.error("Submission failed", { description: msg });
    },
  });

  const handleSubmit = () => {
    if (files.length === 0 && note.trim().length === 0) {
      const msg = "Attach at least one file or add submission notes before submitting.";
      setError(msg);
      toast.error("Cannot submit yet", { description: msg });
      return;
    }
    setError(null);
    submitMutation.mutate();
  };

  if (isLoading || !assignment) {
    return (
      <div className="space-y-5">
        <Skeleton className="h-8 w-72" />
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-4 lg:col-span-2">
            <StatCardSkeleton />
            <StatCardSkeleton />
          </div>
          <StatCardSkeleton />
        </div>
      </div>
    );
  }

  // ---- success screen ----
  if (submitted) {
    return (
      <motion.div
        initial={{ opacity: 0, scale: 0.98 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.3, ease: "easeOut" }}
        className="mx-auto max-w-xl"
      >
        <div className="rounded-xl border border-success/30 bg-card p-8 text-center shadow-card">
          <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-success-soft">
            <CheckCircle2 className="h-7 w-7 text-success" />
          </div>
          <h1 className="mt-4 text-lg font-bold text-foreground">Submission received</h1>
          <p className="mt-1 text-xs text-muted-foreground">
            Submitted at {formatDateTime(submitted.at)} · {submitted.onTime ? "on time" : "late"}
          </p>
          <div className="mt-4 rounded-lg border border-border/70 bg-muted/40 p-3 text-left">
            <p className="flex items-center gap-2 text-xs font-medium text-foreground">
              <FileText className="h-4 w-4 text-brand" />
              {submitted.fileName}
            </p>
            {note.trim() && <p className="mt-1.5 text-[11px] italic text-muted-foreground">“{note.trim()}”</p>}
          </div>
          <div className="mt-6 flex flex-col justify-center gap-2 sm:flex-row">
            <Button asChild className="bg-brand text-white hover:bg-brand/90">
              <Link href={`/assignments/${id}`}>View in assignments</Link>
            </Button>
            <Button asChild variant="outline" className="bg-card">
              <Link href="/assignments">Back to all assignments</Link>
            </Button>
          </div>
        </div>

        <section className="mt-6" aria-label="Submission history">
          <SectionTitle title="Submission history" />
          <SubmissionHistory submissions={assignmentSubmissions} />
        </section>
      </motion.div>
    );
  }

  // ---- main form ----
  const completed = checkedSteps.length;
  const total = assignment.instructions.length;

  return (
    <div className="space-y-5">
      <Button asChild variant="ghost" size="sm" className="-ml-2 text-muted-foreground">
        <Link href={`/assignments/${id}`}>
          <ChevronLeft className="h-4 w-4" />
          Back to assignment
        </Link>
      </Button>

      <div>
        <h1 className="text-xl font-bold tracking-tight text-foreground">Submit — {assignment.title}</h1>
        <p className="mt-0.5 text-[13px] text-muted-foreground">
          {assignment.courseCode} · {assignment.courseName} — due {formatDateTime(assignment.dueAt)}
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        {/* Left: dropzone + notes */}
        <div className="space-y-4 lg:col-span-2">
          <CardSection label="File upload">
            <SectionTitle title="Your work" subtitle={ACCEPTED_HINT} />

            {/* drag & drop zone */}
            <div
              role="button"
              tabIndex={0}
              aria-label="Drag files here or click to browse"
              onClick={() => inputRef.current?.click()}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragActive(false);
                addFiles(e.dataTransfer.files);
              }}
              className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors focus-visible:outline-2 focus-visible:outline-ring ${
                dragActive ? "border-brand bg-brand-soft/60" : "border-border bg-muted/30 hover:border-brand/50 hover:bg-brand-soft/30"
              }`}
            >
              <div className="flex h-11 w-11 items-center justify-center rounded-full bg-brand-soft text-brand">
                <FileUp className="h-5 w-5" />
              </div>
              <p className="mt-3 text-sm font-medium text-foreground">Drag files here or click to browse</p>
              <p className="mt-1 text-[11px] text-muted-foreground">{ACCEPTED_HINT}</p>
              <input
                ref={inputRef}
                type="file"

                className="sr-only"
                onChange={(e) => {
                  addFiles(e.target.files);
                  e.target.value = "";
                }}
              />
            </div>

            {/* file chips */}
            {files.length > 0 && (
              <ul className="mt-3 space-y-2">
                {files.map((f, i) => (
                  <li key={`${f.name}-${i}`} className="flex items-center gap-3 rounded-lg border border-border/70 bg-card px-3 py-2">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-info-soft text-info">
                      <FileText className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs font-medium text-foreground">{f.name}</p>
                      <p className="text-[11px] text-muted-foreground">{f.size}</p>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-7 w-7 text-muted-foreground hover:text-danger"
                      aria-label={`Remove ${f.name}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        removeFile(i);
                      }}
                    >
                      <X className="h-4 w-4" />
                    </Button>
                  </li>
                ))}
              </ul>
            )}

          </CardSection>

          <CardSection label="Submission notes" delay={0.05}>
            <SectionTitle title="Submission notes" subtitle="Anything your instructor should know about this submission" />
            <Textarea
              value={note}
              onChange={(e) => {
                setNote(e.target.value.slice(0, MAX_NOTE));
                setError(null);
              }}
              rows={5}
              placeholder="Submission notes for your instructor — e.g. which parts you found hardest, known limitations, references used…"
              aria-label="Submission notes for your instructor"
            />
            <div className="mt-1.5 flex items-center justify-between">
              {error ? (
                <p className="text-[11px] font-medium text-danger" role="alert">{error}</p>
              ) : (
                <p className="text-[11px] text-muted-foreground">Optional if a file is attached above.</p>
              )}
              <span className={`text-[11px] ${note.length >= MAX_NOTE ? "text-danger" : "text-muted-foreground"}`}>
                {note.length}/{MAX_NOTE}
              </span>
            </div>
          </CardSection>
        </div>

        {/* Right rail: meta + late policy + checklist */}
        <div className="space-y-4">
          <CardSection label="Assignment summary" delay={0.05}>
            <SectionTitle title="Assignment summary" />
            <p className="text-sm font-semibold text-foreground">{assignment.title}</p>
            <p className="mt-0.5 text-xs text-muted-foreground">{assignment.courseCode} · {assignment.courseName}</p>
            <dl className="mt-3 space-y-2 border-t border-border/60 pt-3 text-xs">
              <div className="flex justify-between"><dt className="text-muted-foreground">Max marks</dt><dd className="font-semibold">{assignment.maxMarks}</dd></div>
              <div className="flex justify-between"><dt className="text-muted-foreground">Weightage</dt><dd className="font-semibold">{assignment.weightage}%</dd></div>
              <div className="flex justify-between"><dt className="text-muted-foreground">Estimated effort</dt><dd className="font-semibold">{assignment.estimatedHours}h</dd></div>
            </dl>
            <div className="mt-3 flex items-start gap-2 rounded-lg border border-warning/30 bg-warning-soft p-2.5 text-[11px] leading-relaxed text-foreground/80">
              ⚠ {assignment.latePolicy}
            </div>
          </CardSection>

          <CardSection label="Instruction checklist" delay={0.1}>
            <SectionTitle
              title="Pre-submission checklist"
              subtitle={`${completed} of ${total} steps prepared`}
              actions={<ListChecks className="h-3.5 w-3.5 text-muted-foreground" />}
            />
            <div className="space-y-2.5">
              {assignment.instructions.map((step, i) => {
                const checked = checkedSteps.includes(i);
                return (
                  <div key={i} className="flex items-start gap-2.5">
                    <Checkbox
                      id={`step-${i}`}
                      checked={checked}
                      onCheckedChange={() =>
                        setCheckedSteps((prev) => (prev.includes(i) ? prev.filter((x) => x !== i) : [...prev, i]))
                      }
                    />
                    <Label
                      htmlFor={`step-${i}`}
                      className={`text-xs leading-relaxed ${checked ? "text-muted-foreground line-through" : "text-foreground/90"}`}
                    >
                      {step}
                    </Label>
                  </div>
                );
              })}
            </div>
          </CardSection>

          <motion.div
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.3, delay: 0.15 }}
          >
            <Button
              onClick={handleSubmit}
              disabled={submitMutation.isPending}
              className="h-11 w-full gap-2 bg-brand text-white hover:bg-brand/90"
            >
              {submitMutation.isPending ? (
                <>
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" aria-hidden />
                  Submitting…
                </>
              ) : (
                <>
                  <CheckCircle2 className="h-4 w-4" />
                  Submit assignment
                </>
              )}
            </Button>
            <p className="mt-2 text-center text-[11px] text-muted-foreground">
              Attach a file or add notes — {completed}/{total} checklist steps done.
            </p>
          </motion.div>
        </div>
      </div>

      {/* history below the form (only pre-submit state) */}
      <section aria-label="Submission history">
        <SectionTitle title="Submission history" subtitle={subsLoading ? "Loading…" : undefined} />
        {subsLoading ? (
          <Skeleton className="h-16 w-full rounded-lg" />
        ) : (
          <SubmissionHistory submissions={assignmentSubmissions} />
        )}
      </section>
    </div>
  );
}
