"use client";

// Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
// Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Flag, History, Hourglass } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage } from "@/lib/api";
import { MilestoneTimeline } from "@/components/features/instructor/milestones-dialog";

// ============================================================
// Student's own effort estimate (F10). Students estimate how long the work will take and revise it as
// they go; every revision is kept. Shown beside the instructor's estimate, the hours reported after
// submitting and the hours tracked with the timer, each kept as its own figure. Advisory only: it
// doesn't change the instructor's estimate.
// ============================================================

export function MyEstimateCard({ assessmentId }: { assessmentId: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["my-estimate", assessmentId], queryFn: () => api.getMyEstimate(assessmentId), retry: false });
  const [hours, setHours] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => api.setMyEstimate(assessmentId, Number(hours ?? q.data?.current?.hours), (note ?? q.data?.current?.note ?? "").trim()),
    onSuccess: (d) => {
      qc.setQueryData(["my-estimate", assessmentId], d);
      setHours(null); setNote(null); setError(null);
      toast.success("Estimate saved");
    },
    onError: (e) => setError(errorMessage(e)),
  });
  if (q.isLoading) return <Skeleton className="h-40 w-full" />;
  if (q.isError) return <p role="alert">{errorMessage(q.error)}</p>;
  const d = q.data!;
  const value = hours ?? (d.current ? String(d.current.hours) : "");
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const n = Number(value);
    if (!value || !Number.isFinite(n) || n <= 0 || n > 500) return setError("Enter hours above 0 and up to 500.");
    if (hours === null && note === null) return setError("Change the hours or note to save a new estimate.");
    setError(null);
    save.mutate();
  };
  return (
    <section aria-labelledby="my-est" className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <h2 id="my-est" className="flex items-center gap-2 text-sm font-semibold text-foreground"><Hourglass className="h-4 w-4 text-brand" /> Your time estimate</h2>
      <p className="mt-0.5 text-[11px] text-muted-foreground">How long you think this will take. Revise it any time; your instructor sees only class totals.</p>
      <dl className="mt-3 grid grid-cols-3 gap-2 text-center text-xs">
        <div className="rounded-lg bg-muted/50 p-2"><dt className="text-[10px] text-muted-foreground">Instructor</dt><dd className="font-semibold">{d.instructor_hours} h</dd></div>
        <div className="rounded-lg bg-muted/50 p-2"><dt className="text-[10px] text-muted-foreground">Timer so far</dt><dd className="font-semibold">{d.timer_hours} h</dd></div>
        <div className="rounded-lg bg-muted/50 p-2"><dt className="text-[10px] text-muted-foreground">Reported actual</dt><dd className="font-semibold">{d.reported_actual_hours ?? "—"}{d.reported_actual_hours != null ? " h" : ""}</dd></div>
      </dl>
      <form onSubmit={submit} noValidate className="mt-3 grid gap-2">
        <div className="flex items-end gap-2">
          <div className="grid flex-1 gap-1.5">
            <Label htmlFor="est-h" className="text-xs">{d.current ? "Revise your estimate (hours)" : "Your estimate (hours)"}</Label>
            <Input id="est-h" type="number" min={0} max={500} step="any" value={value} onChange={(e) => setHours(e.target.value)} className="h-9 text-sm" />
          </div>
          <Button type="submit" size="sm" className="h-9 bg-brand text-white hover:bg-brand/90" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
        </div>
        <Input aria-label="Note (optional)" value={note ?? d.current?.note ?? ""} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional), e.g. harder than expected" className="h-8 text-xs" />
        {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      </form>
      {d.history.length > 0 && (
        <details className="mt-3 text-xs">
          <summary className="flex cursor-pointer items-center gap-1 text-muted-foreground"><History className="h-3 w-3" /> History ({d.history.length})</summary>
          <ul className="mt-2 space-y-1">
            {d.history.map((h, i) => (
              <li key={i} className="flex justify-between gap-2">
                <span className="font-medium">{h.hours} h{h.note ? ` · ${h.note}` : ""}</span>
                <span className="text-muted-foreground">{new Date(h.at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export function ProjectMilestones({ assessmentId }: { assessmentId: string }) {
  const q = useQuery({ queryKey: ["milestones", assessmentId], queryFn: () => api.getMilestones(assessmentId) });
  return (
    <section aria-labelledby="proj-ms" className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <h2 id="proj-ms" className="mb-3 flex items-center gap-2 text-sm font-semibold text-foreground"><Flag className="h-4 w-4 text-brand" /> Project milestones</h2>
      {q.isLoading ? <Skeleton className="h-24 w-full" /> : q.isError ? <p role="alert" className="text-xs text-danger">{errorMessage(q.error)}</p> : <MilestoneTimeline rows={q.data ?? []} />}
    </section>
  );
}
