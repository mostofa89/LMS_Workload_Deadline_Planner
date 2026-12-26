"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Archive, CalendarRange, CalendarX2, Pencil, Plus, Snowflake, Sun, Trash2, Umbrella } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState } from "@/components/common/states";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, errorMessage, type TermInfo } from "@/lib/api";
import { useCapabilities } from "@/hooks/use-capabilities";
import { termFormError, termProgress } from "@/lib/config-helpers";
import type { TermInput } from "@/lib/api-remote";
import { FormDialogActions } from "@/components/common/dialog-actions";
import { PageTransition } from "@/components/common/page-transition";
import { ConfirmDialog } from "@/components/common/confirm-dialog";

// ============================================================
// Terms & holidays (/terms). Registrars and administrators (term.manage) create and edit terms,
// archive them (term.archive) and record institution-wide closures. Holidays are used by the study
// planner and by alternative-date suggestions for clashes. Others with exam access see it read-only.
// Every change is checked and audited by the server.
// ============================================================

const ICONS = [Sun, Umbrella, Snowflake, CalendarRange];
type TermRow = TermInfo["terms"][number];
const EMPTY: TermInput = { code: "", name: "", start_date: "", end_date: "" };

const STATUS_STYLE: Record<string, string> = {
  current: "bg-brand-soft text-brand",
  upcoming: "bg-info-soft text-info",
  past: "bg-muted text-muted-foreground",
  archived: "bg-muted text-muted-foreground",
};

function todayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function fmt(iso: string, opts: Intl.DateTimeFormatOptions = { dateStyle: "medium" }) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, opts);
}

function TermDialog({ open, onOpenChange, term }: { open: boolean; onOpenChange: (o: boolean) => void; term: TermRow | null }) {
  const qc = useQueryClient();
  const creating = term === null;
  const [form, setForm] = useState<TermInput>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [seed, setSeed] = useState<string | null>(null);
  // Reset the form whenever the dialog opens for a different term.
  const key = open ? (term?.id ?? "new") : null;
  if (key !== seed) {
    setSeed(key);
    setForm(term ? { code: term.code, name: term.name, start_date: term.start, end_date: term.end } : EMPTY);
    setError(null);
  }

  const save = useMutation({
    mutationFn: () =>
      creating
        ? api.createTerm({ ...form, code: form.code.trim(), name: form.name.trim() })
        : api.updateTerm(term!.id, { name: form.name.trim(), start_date: form.start_date, end_date: form.end_date }),
    onSuccess: () => {
      toast.success(creating ? "Term created" : "Term updated");
      qc.invalidateQueries({ queryKey: ["terms"] });
      qc.invalidateQueries({ queryKey: ["semester"] });
      qc.invalidateQueries({ queryKey: ["term-records"] });
      onOpenChange(false);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problem = termFormError(form, creating);
    if (problem) return setError(problem);
    setError(null);
    save.mutate();
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <form onSubmit={submit} noValidate>
          <DialogHeader>
            <DialogTitle>{creating ? "New term" : `Edit ${term?.name}`}</DialogTitle>
            <DialogDescription>
              {creating ? "Courses are attached to a term. The code can't be changed later." : "Changing dates affects which term is current."}
            </DialogDescription>
          </DialogHeader>
          <div className="mt-4 grid gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="t-code" className="text-xs">Code</Label>
              <Input id="t-code" value={form.code} maxLength={20} disabled={!creating} placeholder="F27"
                onChange={(e) => setForm({ ...form, code: e.target.value })} className="h-9 text-sm" />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="t-name" className="text-xs">Name</Label>
              <Input id="t-name" value={form.name} maxLength={100} placeholder="Fall 2027"
                onChange={(e) => setForm({ ...form, name: e.target.value })} className="h-9 text-sm" />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <Label htmlFor="t-start" className="text-xs">Starts</Label>
                <Input id="t-start" type="date" value={form.start_date}
                  onChange={(e) => setForm({ ...form, start_date: e.target.value })} className="h-9 text-sm" />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="t-end" className="text-xs">Ends</Label>
                <Input id="t-end" type="date" value={form.end_date} min={form.start_date || undefined}
                  onChange={(e) => setForm({ ...form, end_date: e.target.value })} className="h-9 text-sm" />
              </div>
            </div>
            {error && <p role="alert" className="text-xs text-danger">{error}</p>}
          </div>
          <FormDialogActions onCancel={() => onOpenChange(false)} disabled={save.isPending}>{save.isPending ? "Saving…" : creating ? "Create term" : "Save changes"}</FormDialogActions>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function AddHoliday() {
  const qc = useQueryClient();
  const [day, setDay] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => api.createHoliday(day, name.trim()),
    onSuccess: () => {
      toast.success("Holiday added");
      setDay(""); setName(""); setError(null);
      qc.invalidateQueries({ queryKey: ["terms"] });
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!day) return setError("Choose a date.");
    if (!name.trim()) return setError("Enter a name for the holiday.");
    setError(null);
    add.mutate();
  };
  return (
    <form onSubmit={submit} noValidate className="rounded-xl border border-border/60 bg-card p-3.5 shadow-card" aria-label="Add a holiday">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="grid gap-1.5">
          <Label htmlFor="h-day" className="text-xs">Date</Label>
          <Input id="h-day" type="date" value={day} onChange={(e) => setDay(e.target.value)} className="h-9 text-sm sm:w-44" />
        </div>
        <div className="grid flex-1 gap-1.5">
          <Label htmlFor="h-name" className="text-xs">Name</Label>
          <Input id="h-name" value={name} maxLength={100} placeholder="Independence Day" onChange={(e) => setName(e.target.value)} className="h-9 text-sm" />
        </div>
        <Button type="submit" size="sm" className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90" disabled={add.isPending}>
          <Plus className="h-3.5 w-3.5" /> {add.isPending ? "Adding…" : "Add holiday"}
        </Button>
      </div>
      {error && <p role="alert" className="mt-2 text-xs text-danger">{error}</p>}
    </form>
  );
}

export default function TermsPage() {
  const qc = useQueryClient();
  const { can } = useCapabilities();
  const canManage = can("terms.access");
  const q = useQuery({ queryKey: ["terms"], queryFn: () => api.getTerms() });
  const data = q.data;
  const today = todayIso();

  const [editing, setEditing] = useState<TermRow | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [archiving, setArchiving] = useState<TermRow | null>(null);
  const [removing, setRemoving] = useState<{ id: string; name: string } | null>(null);

  const archive = useMutation({
  mutationFn: (id: string) => api.archiveTerm(id),

  onSuccess: async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["terms"] }),
      qc.invalidateQueries({ queryKey: ["term-records"] }),
      qc.invalidateQueries({ queryKey: ["course-admin"] }),
      qc.invalidateQueries({ queryKey: ["semester"] }),
    ]);

    toast.success("Term archived");
  },

  onError: (e) => toast.error(errorMessage(e)),

  onSettled: () => setArchiving(null),
});
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteHoliday(id),
    onSuccess: () => { toast.success("Holiday removed"); qc.invalidateQueries({ queryKey: ["terms"] }); },
    onError: (e) => toast.error(errorMessage(e)),
    onSettled: () => setRemoving(null),
  });

  const openEditor = (t: TermRow | null) => { setEditing(t); setDialogOpen(true); };

  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Terms & holidays"
        subtitle={canManage ? "Academic calendar structure and institution-wide closures. Changes are audited." : "Academic calendar structure and institution-wide closures"}
        actions={canManage && (
          <Button size="sm" className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90" onClick={() => openEditor(null)}>
            <Plus className="h-3.5 w-3.5" /> New term
          </Button>
        )}
      />

      {q.isError && <p role="alert" className="text-sm text-danger">{errorMessage(q.error)}</p>}

      <div className="grid gap-4 md:grid-cols-2">
        {(data?.terms ?? []).map((t) => {
          const pct = t.status === "current" ? termProgress(t.start, t.end, today) : t.status === "past" || t.status === "archived" ? 100 : 0;
          return (
            <Card key={t.id} className={t.status === "current" ? "border-brand/40 shadow-card" : "shadow-card"}>
              <CardHeader className="flex-row items-start justify-between gap-2 space-y-0 pb-2">
                <div className="min-w-0">
                  <CardTitle className="truncate text-sm text-foreground">{t.name}</CardTitle>
                  <p className="font-mono text-[11px] text-muted-foreground">{t.code}</p>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <Badge className={STATUS_STYLE[t.status] ?? STATUS_STYLE.past}>{t.status}</Badge>
                  {canManage && t.status !== "archived" && (
                    <>
                      <Button size="icon" variant="ghost" className="h-7 w-7" aria-label={`Edit ${t.name}`} onClick={() => openEditor(t)}>
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                      <Button size="icon" variant="ghost" className="h-7 w-7 text-warning" aria-label={`Archive ${t.name}`} onClick={() => setArchiving(t)}>
                        <Archive className="h-3.5 w-3.5" />
                      </Button>
                    </>
                  )}
                </div>
              </CardHeader>
              <CardContent className="space-y-2">
                <div className="flex items-center justify-between gap-2 text-xs text-foreground/70">
                  <span>{fmt(t.start)} → {fmt(t.end)}</span>
                  <span className="font-semibold text-foreground">{t.weeks} weeks</span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-label={`${t.name} elapsed`} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
                  <div className="h-full rounded-full bg-brand" style={{ width: `${pct}%` }} />
                </div>
              </CardContent>
            </Card>
          );
        })}
        {q.isLoading && Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28 w-full" />)}
      </div>
      {data && data.terms.length === 0 && (
        <EmptyState icon={CalendarRange} title="No terms yet" description={canManage ? "Create the first term to attach courses to it." : "Terms appear here once the registrar adds them."} />
      )}

      <div className="space-y-3">
        <h2 className="text-sm font-semibold text-foreground">Holidays & closures</h2>
        {canManage && <AddHoliday />}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {(data?.holidays ?? []).map((h, i) => {
            const Icon = ICONS[i % ICONS.length];
            return (
              <div key={h.id} className="flex items-center gap-3 rounded-xl border border-border/60 bg-card p-3.5 shadow-card">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-info-soft">
                  <Icon className="h-4 w-4 text-info" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-semibold text-foreground">{h.name}</p>
                  <p className="text-[11px] text-muted-foreground">
                    {fmt(h.start, { month: "short", day: "numeric", year: "numeric" })}
                    {h.start !== h.end && ` – ${fmt(h.end, { month: "short", day: "numeric" })}`}
                    {" · "}{h.days} day{h.days > 1 ? "s" : ""}
                  </p>
                </div>
                {canManage && (
                  <Button size="icon" variant="ghost" className="h-7 w-7 shrink-0 text-danger hover:text-danger" aria-label={`Remove ${h.name}`} onClick={() => setRemoving({ id: h.id, name: h.name })}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                )}
              </div>
            );
          })}
        </div>
        {data && data.holidays.length === 0 && (
          <EmptyState icon={CalendarX2} title="No holidays recorded" description="Closures added here are skipped by the study planner and by alternative-date suggestions." />
        )}
      </div>

      <TermDialog open={dialogOpen} onOpenChange={setDialogOpen} term={editing} />

      <ConfirmDialog
        open={archiving !== null}
        onClose={() => setArchiving(null)}
        title={<>Archive {archiving?.name}?</>}
        description="The term and all of its courses become read-only. This can&apos;t be undone from the web UI."
        pending={archive.isPending}
        onConfirm={() => { if (archiving) archive.mutate(archiving.id); }}
      >
        {archive.isPending ? "Archiving…" : "Archive term"}
      </ConfirmDialog>

      <ConfirmDialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        title={<>Remove {removing?.name}?</>}
        description="The study planner and clash suggestions will treat this day as a normal day again."
        pending={remove.isPending}
        onConfirm={() => { if (removing) remove.mutate(removing.id); }}
      >
        {remove.isPending ? "Removing…" : "Remove holiday"}
      </ConfirmDialog>
    </PageTransition>
  );
}
