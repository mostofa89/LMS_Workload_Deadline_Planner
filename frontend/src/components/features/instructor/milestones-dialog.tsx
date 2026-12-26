"use client";

// Feature F9 / FR-09 — Project Milestones (Owner: Member 2)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertTriangle, Flag, Pencil, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, errorMessage, type MilestoneBody, type MilestoneRow } from "@/lib/api";
import { isoToLocalInput, localInputToIso } from "@/lib/config-helpers";

// ============================================================
// Project milestones (F9): phases of a project assessment with their own deadlines, weight, progress
// and dependencies. The server orders them, rejects dependency cycles and flags milestones that are
// due before what they depend on. Milestones appear in the calendar and the workload views.
// ============================================================

const EMPTY: MilestoneBody = { title: "", deliverable: "", due_at: "", weight: 0, progress: 0, depends_on: [] };

function MilestoneForm({ assessmentId, all, editing, onDone }: { assessmentId: string; all: MilestoneRow[]; editing: MilestoneRow | null; onDone: () => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState<MilestoneBody>(editing
    ? { title: editing.title, deliverable: editing.deliverable, due_at: isoToLocalInput(editing.due_at), weight: editing.weight, progress: editing.progress, depends_on: editing.depends_on }
    : EMPTY);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      const body = { ...f, title: f.title.trim(), deliverable: f.deliverable.trim(), due_at: localInputToIso(f.due_at) };
      return editing ? api.editMilestone(editing.id, body) : api.addMilestone(assessmentId, body);
    },
    onSuccess: async (rows) => {
  qc.setQueryData(["milestones", assessmentId], rows);

  await qc.invalidateQueries({
    queryKey: ["calendar-events"],
  });

  toast.success(
    editing ? "Milestone updated" : "Milestone added"
  );

  onDone();
},
    onError: (e) => setError(errorMessage(e)),
  });
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!f.title.trim()) return setError("Enter a title.");
    if (!f.due_at) return setError("Choose a due date and time.");
    if (f.weight < 0 || f.weight > 100 || f.progress < 0 || f.progress > 100) return setError("Weight and progress must be 0–100.");
    setError(null);
    save.mutate();
  };
  const others = all.filter((m) => m.id !== editing?.id);
  return (
    <form onSubmit={submit} noValidate className="grid gap-3 rounded-lg border border-border/70 p-3">
      <p className="text-xs font-semibold text-foreground">{editing ? `Edit “${editing.title}”` : "New milestone"}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="grid gap-1.5"><Label htmlFor="ms-t" className="text-xs">Title</Label>
          <Input id="ms-t" value={f.title} maxLength={200} onChange={(e) => setF({ ...f, title: e.target.value })} className="h-9 text-sm" /></div>
        <div className="grid gap-1.5"><Label htmlFor="ms-d" className="text-xs">Due</Label>
          <Input id="ms-d" type="datetime-local" value={f.due_at} onChange={(e) => setF({ ...f, due_at: e.target.value })} className="h-9 text-sm" /></div>
      </div>
      <div className="grid gap-1.5"><Label htmlFor="ms-del" className="text-xs">Deliverable (optional)</Label>
        <Input id="ms-del" value={f.deliverable} maxLength={300} onChange={(e) => setF({ ...f, deliverable: e.target.value })} placeholder="For example: draft SRS document" className="h-9 text-sm" /></div>
      <div className="grid grid-cols-2 gap-3">
        <div className="grid gap-1.5"><Label htmlFor="ms-w" className="text-xs">Weight %</Label>
          <Input id="ms-w" type="number" min={0} max={100} value={f.weight} onChange={(e) => setF({ ...f, weight: Number(e.target.value) })} className="h-9 text-sm" /></div>
        <div className="grid gap-1.5"><Label htmlFor="ms-p" className="text-xs">Progress %</Label>
          <Input id="ms-p" type="number" min={0} max={100} value={f.progress} onChange={(e) => setF({ ...f, progress: Number(e.target.value) })} className="h-9 text-sm" /></div>
      </div>
      {others.length > 0 && (
        <fieldset className="grid gap-1.5">
          <legend className="text-xs font-medium">Depends on</legend>
          {others.map((m) => (
            <label key={m.id} className="flex items-center gap-2 text-xs">
              <Checkbox checked={f.depends_on.includes(m.id)} onCheckedChange={(c) => setF({ ...f, depends_on: c ? [...f.depends_on, m.id] : f.depends_on.filter((x) => x !== m.id) })} />
              {m.title}
            </label>
          ))}
        </fieldset>
      )}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      <div className="flex justify-end gap-2">
        <Button type="button" size="sm" variant="outline" onClick={onDone}>Cancel</Button>
        <Button type="submit" size="sm" className="bg-brand text-white hover:bg-brand/90" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save milestone"}</Button>
      </div>
    </form>
  );
}

/** Read-only timeline (students and everyone who can see the assessment). */
export function MilestoneTimeline({ rows }: { rows: MilestoneRow[] }) {
  if (!rows.length) return <p className="text-xs text-muted-foreground">No milestones for this project yet.</p>;
  const names = new Map(rows.map((m) => [m.id, m.title]));
  return (
    <ol className="space-y-2">
      {rows.map((m) => (
        <li key={m.id} className="rounded-lg border border-border/60 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="flex items-center gap-1.5 text-sm font-medium text-foreground"><Flag className="h-3.5 w-3.5 text-brand" /> {m.title}</p>
            <span className="text-[11px] text-muted-foreground">Due {new Date(m.due_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}{m.weight ? ` · ${m.weight}%` : ""}</span>
          </div>
          {m.deliverable && <p className="mt-0.5 text-xs text-muted-foreground">{m.deliverable}</p>}
          <div className="mt-2 flex items-center gap-2"><Progress value={m.progress} className="h-1.5 flex-1" aria-label={`${m.title} progress`} /><span className="text-[11px]">{m.progress}%</span></div>
          {m.depends_on.length > 0 && <p className="mt-1 text-[11px] text-muted-foreground">After: {m.depends_on.map((d) => names.get(d) ?? "another milestone").join(", ")}</p>}
          {m.warnings.map((w) => <p key={w} className="mt-1 flex items-center gap-1 text-[11px] text-warning"><AlertTriangle className="h-3 w-3" /> {w}</p>)}
        </li>
      ))}
    </ol>
  );
}

export function MilestonesDialog({ assessmentId, title, open, onOpenChange }: { assessmentId: string | null; title: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const q = useQuery({ queryKey: ["milestones", assessmentId], queryFn: () => api.getMilestones(assessmentId!), enabled: open && !!assessmentId });
  const [form, setForm] = useState<{ editing: MilestoneRow | null } | null>(null);
  const rows = q.data ?? [];
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) setForm(null); onOpenChange(o); }}>
      <DialogContent className="max-h-[90vh] max-w-xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Milestones · {title}</DialogTitle>
          <DialogDescription>Phases with their own deadlines. Cycles in dependencies are refused.</DialogDescription>
        </DialogHeader>
        {q.isLoading && <Skeleton className="h-32 w-full" />}
        {q.isError && <p role="alert" className="text-xs text-danger">{errorMessage(q.error)}</p>}
        {q.data && (
          <div className="grid gap-3">
            {form ? (
              <MilestoneForm key={form.editing?.id ?? "new"} assessmentId={assessmentId!} all={rows} editing={form.editing} onDone={() => setForm(null)} />
            ) : (
              <Button size="sm" className="w-fit gap-1.5 bg-brand text-white hover:bg-brand/90" onClick={() => setForm({ editing: null })}><Plus className="h-3.5 w-3.5" /> Add milestone</Button>
            )}
            <MilestoneTimeline rows={rows} />
            {rows.length > 0 && !form && (
              <div className="flex flex-wrap gap-1.5">
                {rows.map((m) => (
                  <Button key={m.id} size="sm" variant="outline" className="h-7 gap-1 text-[11px]" onClick={() => setForm({ editing: m })}><Pencil className="h-3 w-3" /> {m.title}</Button>
                ))}
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
