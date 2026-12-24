"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
// Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
// Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertTriangle, Ban, CalendarClock, Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, ApiError, errorMessage, type AssessmentDetail, type AssessmentWarning, type LatePolicyBody } from "@/lib/api";
import { isoToLocalInput, localInputToIso } from "@/lib/config-helpers";
import { useCapabilities } from "@/hooks/use-capabilities";

// ============================================================
// Features F5 / FR-05 (Member 2), F8 / FR-08 (Member 2), F9, F10 / FR-10 (Member 3).
// Manage one assessment (F5, F8, F10): edit details and dates, set its late policy (grace, per-day
// penalty, cap, cut-off), publish now or on a schedule, cancel with a reason, and see the students'
// own effort estimates (aggregate only, hidden for small groups). Clash/overload warnings from the
// server are shown and must be confirmed. Edits carry the version they were based on, so a stale
// edit is refused instead of overwriting someone else's change.
// ============================================================

const DEFAULT_POLICY: LatePolicyBody = { mode: "per_day", grace_minutes: 0, percent_per_day: 10, max_deduction_percent: 50, hard_cutoff_hours: null };

function Warnings({ items }: { items: AssessmentWarning[] }) {
  if (!items.length) return null;
  return (
    <div role="alert" className="rounded-lg border border-warning/40 bg-warning-soft p-3 text-xs">
      <p className="flex items-center gap-1.5 font-semibold text-warning"><AlertTriangle className="h-3.5 w-3.5" /> Check before continuing</p>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-foreground">
        {items.map((w, i) => <li key={i}>{String(w.message ?? w.code ?? "Warning")}</li>)}
      </ul>
    </div>
  );
}

function warningsOf(e: unknown): AssessmentWarning[] | null {
  if (e instanceof ApiError && (e.code === "PUBLISH_WARNINGS" || e.code === "RESCHEDULE_CONFIRMATION_REQUIRED")) {
    const d = e.details as { warnings?: AssessmentWarning[] } | undefined;
    return d?.warnings?.length ? d.warnings : [{ message: e.message }];
  }
  return null;
}

function DetailsTab({ a, onSaved }: { a: AssessmentDetail; onSaved: (x: AssessmentDetail) => void }) {
  const [f, setF] = useState({
    title: a.title, description: a.description, release_at: isoToLocalInput(a.release_at), due_at: isoToLocalInput(a.due_at),
    weight: String(a.weight), max_marks: String(a.max_marks), estimated_effort_hours: String(a.estimated_effort_hours),
  });
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<AssessmentWarning[] | null>(null);
  const save = useMutation({
    mutationFn: (confirm: boolean) => api.updateAssessment(a.id, {
      expected_version: a.version,
      title: f.title.trim(), description: f.description,
      release_at: f.release_at ? localInputToIso(f.release_at) : null,
      due_at: localInputToIso(f.due_at),
      weight: Number(f.weight), max_marks: Number(f.max_marks), estimated_effort_hours: Number(f.estimated_effort_hours),
      confirm_warnings: confirm, confirm_reschedule: confirm,
    }),
    onSuccess: (x) => { setPending(null); setError(null); toast.success("Assessment updated"); onSaved(x); },
    onError: (e) => { const w = warningsOf(e); if (w) setPending(w); else setError(errorMessage(e)); },
  });
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!f.title.trim()) return setError("Enter a title.");
    if (!f.due_at) return setError("Choose a due date and time.");
    if (f.release_at && f.release_at >= f.due_at) return setError("The release date must be before the due date.");
    for (const [k, label, max] of [["weight", "Weight", 100], ["max_marks", "Maximum marks", 10000], ["estimated_effort_hours", "Estimated effort", 500]] as const) {
      const n = Number(f[k]);
      if (!Number.isFinite(n) || n < 0 || n > max) return setError(`${label} must be between 0 and ${max}.`);
    }
    setError(null);
    save.mutate(false);
  };
  return (
    <form onSubmit={submit} noValidate className="grid gap-3">
      <div className="grid gap-1.5"><Label htmlFor="am-title" className="text-xs">Title</Label>
        <Input id="am-title" value={f.title} maxLength={200} onChange={(e) => setF({ ...f, title: e.target.value })} className="h-9 text-sm" /></div>
      <div className="grid gap-1.5"><Label htmlFor="am-desc" className="text-xs">Description and submission instructions</Label>
        <Textarea id="am-desc" rows={4} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} className="text-sm" /></div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="grid gap-1.5"><Label htmlFor="am-rel" className="text-xs">Available from (optional)</Label>
          <Input id="am-rel" type="datetime-local" value={f.release_at} onChange={(e) => setF({ ...f, release_at: e.target.value })} className="h-9 text-sm" /></div>
        <div className="grid gap-1.5"><Label htmlFor="am-due" className="text-xs">Due</Label>
          <Input id="am-due" type="datetime-local" value={f.due_at} onChange={(e) => setF({ ...f, due_at: e.target.value })} className="h-9 text-sm" /></div>
      </div>
      <div className="grid grid-cols-3 gap-3">
        <div className="grid gap-1.5"><Label htmlFor="am-w" className="text-xs">Weight %</Label>
          <Input id="am-w" type="number" min={0} max={100} value={f.weight} onChange={(e) => setF({ ...f, weight: e.target.value })} className="h-9 text-sm" /></div>
        <div className="grid gap-1.5"><Label htmlFor="am-m" className="text-xs">Max marks</Label>
          <Input id="am-m" type="number" min={1} value={f.max_marks} onChange={(e) => setF({ ...f, max_marks: e.target.value })} className="h-9 text-sm" /></div>
        <div className="grid gap-1.5"><Label htmlFor="am-e" className="text-xs">Effort (h)</Label>
          <Input id="am-e" type="number" min={0} step={0.5} value={f.estimated_effort_hours} onChange={(e) => setF({ ...f, estimated_effort_hours: e.target.value })} className="h-9 text-sm" /></div>
      </div>
      {pending && <Warnings items={pending} />}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      <div className="flex justify-end gap-2">
        {pending ? (
          <Button type="button" size="sm" className="bg-warning text-white" disabled={save.isPending} onClick={() => save.mutate(true)}>Save anyway</Button>
        ) : (
          <Button type="submit" size="sm" className="bg-brand text-white hover:bg-brand/90" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save changes"}</Button>
        )}
      </div>
    </form>
  );
}

function PolicyTab({ a, onSaved }: { a: AssessmentDetail; onSaved: (x: AssessmentDetail) => void }) {
  const [p, setP] = useState<LatePolicyBody>(a.late_policy ?? DEFAULT_POLICY);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    // F8: dedicated endpoint so Course Coordinators (latepolicy.manage) can save without editing the assessment.
    mutationFn: () => api.setLatePolicy(a.id, p),
    onSuccess: (x) => { setError(null); toast.success("Late policy saved"); onSaved(x); },
    onError: (e) => setError(errorMessage(e)),
  });
  const num = (k: keyof LatePolicyBody, v: string) => setP({ ...p, [k]: v === "" ? (k === "hard_cutoff_hours" ? null : 0) : Number(v) });
  return (
    <form onSubmit={(e) => { e.preventDefault(); save.mutate(); }} noValidate className="grid gap-3">
      <p className="text-xs text-muted-foreground">
        Penalties use each student&apos;s effective due date, so an approved extension moves the late window for that student only.
        {!a.late_policy && " This assessment currently uses the course or institution default."}
      </p>
      <div className="grid gap-1.5"><Label className="text-xs">Rule</Label>
        <Select value={p.mode} onValueChange={(v) => setP({ ...p, mode: v as LatePolicyBody["mode"] })}>
          <SelectTrigger className="h-9 text-sm" aria-label="Late policy rule"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="no_late">No late submissions</SelectItem>
            <SelectItem value="grace_only">Grace period only</SelectItem>
            <SelectItem value="per_day">Penalty per day late</SelectItem>
          </SelectContent>
        </Select></div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="grid gap-1.5"><Label htmlFor="lp-g" className="text-xs">Grace period (minutes)</Label>
          <Input id="lp-g" type="number" min={0} max={1440} value={p.grace_minutes} disabled={p.mode === "no_late"} onChange={(e) => num("grace_minutes", e.target.value)} className="h-9 text-sm" /></div>
        <div className="grid gap-1.5"><Label htmlFor="lp-d" className="text-xs">Penalty per day (%)</Label>
          <Input id="lp-d" type="number" min={0} max={100} value={p.percent_per_day} disabled={p.mode !== "per_day"} onChange={(e) => num("percent_per_day", e.target.value)} className="h-9 text-sm" /></div>
        <div className="grid gap-1.5"><Label htmlFor="lp-c" className="text-xs">Maximum penalty (%)</Label>
          <Input id="lp-c" type="number" min={0} max={100} value={p.max_deduction_percent} disabled={p.mode !== "per_day"} onChange={(e) => num("max_deduction_percent", e.target.value)} className="h-9 text-sm" /></div>
        <div className="grid gap-1.5"><Label htmlFor="lp-x" className="text-xs">Close submissions after (hours late, blank = never)</Label>
          <Input id="lp-x" type="number" min={0} max={1440} value={p.hard_cutoff_hours ?? ""} disabled={p.mode === "no_late"} onChange={(e) => num("hard_cutoff_hours", e.target.value)} className="h-9 text-sm" /></div>
      </div>
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      <div className="flex justify-end"><Button type="submit" size="sm" className="bg-brand text-white hover:bg-brand/90" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save policy"}</Button></div>
    </form>
  );
}

// F8: late submissions with their penalty; staff holding penalty.waive (instructor, coordinator) waive with a reason.
function LateSubmissions({ id }: { id: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["late-submissions", id], queryFn: () => api.getLateSubmissions(id), retry: false });
  const [reason, setReason] = useState<Record<string, string>>({});
  const waive = useMutation({
    mutationFn: (sid: string) => api.waiveLatePenalty(sid, (reason[sid] ?? "").trim()),
    onSuccess: () => { toast.success("Late penalty waived"); void qc.invalidateQueries({ queryKey: ["late-submissions", id] }); },
    onError: (e) => toast.error("Couldn't waive", { description: errorMessage(e) }),
  });
  if (q.isError) return null; // the caller can't waive for this assessment
  if (q.isLoading) return <Skeleton className="h-16 w-full" />;
  const rows = q.data ?? [];
  return (
    <div className="mt-4 space-y-2 border-t border-border/60 pt-3">
      <p className="text-xs font-semibold text-foreground">Late submissions</p>
      {rows.length === 0 ? (
        <p className="text-xs text-muted-foreground">No late submissions.</p>
      ) : rows.map((r) => (
        <div key={r.submissionId} className="flex flex-wrap items-center gap-2 rounded-lg bg-muted/40 p-2 text-xs">
          <span className="min-w-32 flex-1 font-medium text-foreground">{r.studentName}</span>
          <span className="text-muted-foreground">−{r.penaltyPercent}%</span>
          {r.waived ? (
            <span className="text-success">Waived · {r.waiverReason}</span>
          ) : (
            <>
              <Input aria-label={`Waiver reason for ${r.studentName}`} placeholder="Reason (required)" value={reason[r.submissionId] ?? ""} onChange={(e) => setReason({ ...reason, [r.submissionId]: e.target.value })} className="h-8 w-48 text-xs" />
              <Button size="sm" variant="outline" className="h-8 text-xs" disabled={waive.isPending || (reason[r.submissionId] ?? "").trim().length < 5} onClick={() => waive.mutate(r.submissionId)}>Waive</Button>
            </>
          )}
        </div>
      ))}
    </div>
  );
}

function PublishTab({ a, onSaved, onClose }: { a: AssessmentDetail; onSaved: (x: AssessmentDetail) => void; onClose: () => void }) {
  const [when, setWhen] = useState("");
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState<AssessmentWarning[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const publish = useMutation({
    mutationFn: (confirm: boolean) => api.publishAssessment(a.id, when ? localInputToIso(when) : null, confirm),
    onSuccess: (x) => { setPending(null); setError(null); toast.success(x.state === "scheduled" ? "Publication scheduled" : "Published — students are notified"); onSaved(x); },
    onError: (e) => { const w = warningsOf(e); if (w) setPending(w); else setError(errorMessage(e)); },
  });
  const cancel = useMutation({
    mutationFn: () => api.cancelAssessment(a.id, reason.trim()),
    onSuccess: () => { toast.success("Assessment cancelled"); onClose(); },
    onError: (e) => setError(errorMessage(e)),
  });
  const canPublish = a.state === "draft" || a.state === "scheduled";
  return (
    <div className="grid gap-4">
      <p className="text-xs text-muted-foreground">Current state: <span className="font-semibold text-foreground">{a.state}</span>{a.publish_at && a.state === "scheduled" ? ` (publishes ${new Date(a.publish_at).toLocaleString()})` : ""}</p>
      {canPublish && (
        <div className="grid gap-2 rounded-lg border border-border/70 p-3">
          <Label htmlFor="pub-at" className="text-xs">Publish at (leave blank to publish now)</Label>
          <Input id="pub-at" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} className="h-9 text-sm sm:w-64" />
          {pending && <Warnings items={pending} />}
          <div className="flex gap-2">
            <Button size="sm" className="gap-1.5 bg-brand text-white hover:bg-brand/90" disabled={publish.isPending} onClick={() => publish.mutate(!!pending)}>
              {when ? <CalendarClock className="h-3.5 w-3.5" /> : <Send className="h-3.5 w-3.5" />}
              {pending ? "Publish anyway" : when ? "Schedule" : "Publish now"}
            </Button>
          </div>
        </div>
      )}
      {a.state !== "canceled" && (
        <div className="grid gap-2 rounded-lg border border-danger/30 p-3">
          <Label htmlFor="cx-reason" className="text-xs">Cancel this assessment (students are told; a reason is required)</Label>
          <Textarea id="cx-reason" rows={2} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="For example: merged into the final project" className="text-sm" />
          <div><Button size="sm" variant="outline" className="gap-1.5 text-danger" disabled={cancel.isPending || reason.trim().length < 5} onClick={() => cancel.mutate()}>
            <Ban className="h-3.5 w-3.5" /> {cancel.isPending ? "Cancelling…" : "Cancel assessment"}
          </Button></div>
        </div>
      )}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </div>
  );
}

function EstimatesTab({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["estimate-summary", id], queryFn: () => api.getEstimateSummary(id) });
  if (q.isLoading) return <Skeleton className="h-20 w-full" />;
  if (q.isError) return <p role="alert" className="text-xs text-danger">{errorMessage(q.error)}</p>;
  const s = q.data!;
  return (
    <div className="grid gap-2 text-sm">
      <p className="text-xs text-muted-foreground">Students&apos; own estimates are advisory. They never change your estimate or the workload calculations.</p>
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <div className="rounded-lg bg-muted/50 p-2"><dt className="text-[11px] text-muted-foreground">Your estimate</dt><dd className="font-semibold">{s.instructor_hours} h</dd></div>
        <div className="rounded-lg bg-muted/50 p-2"><dt className="text-[11px] text-muted-foreground">Students who estimated</dt><dd className="font-semibold">{s.students}</dd></div>
        <div className="rounded-lg bg-muted/50 p-2"><dt className="text-[11px] text-muted-foreground">Median</dt><dd className="font-semibold">{s.suppressed ? "—" : `${s.median_hours ?? "—"} h`}</dd></div>
        <div className="rounded-lg bg-muted/50 p-2"><dt className="text-[11px] text-muted-foreground">Mean</dt><dd className="font-semibold">{s.suppressed ? "—" : `${s.mean_hours ?? "—"} h`}</dd></div>
      </dl>
      {s.suppressed && <p className="text-xs text-muted-foreground">Hidden until at least {s.min_cohort} students have estimated, to protect privacy.</p>}
    </div>
  );
}

export function AssessmentManageDialog({ id, open, onOpenChange }: { id: string | null; open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const { can } = useCapabilities();
  // A Course Coordinator holds latepolicy.manage but cannot edit/publish the assessment itself (F8).
  const policyOnly = can("latepolicy.manage") && !can("grading.grade");
  const q = useQuery({ queryKey: ["assessment-detail", id], queryFn: () => api.getAssessmentDetail(id!), enabled: open && !!id });
  const onSaved = (x: AssessmentDetail) => {
    qc.setQueryData(["assessment-detail", id], x);
    qc.invalidateQueries({ queryKey: ["assessments"] });
  };
  const close = () => { qc.invalidateQueries({ queryKey: ["assessments"] }); onOpenChange(false); };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{q.data ? `${q.data.course_code} · ${q.data.title}` : "Assessment"}</DialogTitle>
          <DialogDescription>Edit, set the late policy, publish or cancel. Changes are checked for deadline clashes.</DialogDescription>
        </DialogHeader>
        {q.isLoading && <Skeleton className="h-48 w-full" />}
        {q.isError && <p role="alert" className="text-xs text-danger">{errorMessage(q.error)}</p>}
        {q.data && (
          <Tabs defaultValue={policyOnly ? "policy" : "details"} className="mt-2">
            <TabsList className="flex w-full flex-wrap">
              {!policyOnly && <TabsTrigger value="details" className="text-xs">Details</TabsTrigger>}
              <TabsTrigger value="policy" className="text-xs">Late policy</TabsTrigger>
              {!policyOnly && <TabsTrigger value="publish" className="text-xs">Publish / cancel</TabsTrigger>}
              <TabsTrigger value="estimates" className="text-xs">Student estimates</TabsTrigger>
            </TabsList>
            {!policyOnly && <TabsContent value="details" className="mt-3"><DetailsTab key={`d${q.data.version}`} a={q.data} onSaved={onSaved} /></TabsContent>}
            <TabsContent value="policy" className="mt-3">
              <PolicyTab key={`p${q.data.version}`} a={q.data} onSaved={onSaved} />
              <LateSubmissions id={q.data.id} />
            </TabsContent>
            {!policyOnly && <TabsContent value="publish" className="mt-3"><PublishTab a={q.data} onSaved={onSaved} onClose={close} /></TabsContent>}
            <TabsContent value="estimates" className="mt-3"><EstimatesTab id={q.data.id} /></TabsContent>
          </Tabs>
        )}
      </DialogContent>
    </Dialog>
  );
}
