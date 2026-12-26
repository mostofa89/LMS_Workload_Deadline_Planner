"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Lock, Mail, Pencil, RotateCcw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, errorMessage, type NotificationTemplateRow } from "@/lib/api";
import { templateFieldError } from "@/lib/config-helpers";

// ============================================================
// Admin — notification templates. Administrators (config.manage) can reword event notifications for
// their institution using the placeholders the built-in template provides. Security messages
// (sign-in codes, password reset, email confirmation) ship with the release and stay locked.
// Edits and resets are validated and audited by the server (PUT/DELETE /app/notification-templates).
// ============================================================

const FIELDS = [
  { key: "title", label: "title", multiline: false },
  { key: "body", label: "body", multiline: true },
  { key: "why", label: "reason (why you got this)", multiline: false },
] as const;

function TemplateEditor({ row, onClose }: { row: NotificationTemplateRow; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ title: row.title, body: row.body, why: row.why });
  const [error, setError] = useState<string | null>(null);
  const done = (msg: string) => (updated: NotificationTemplateRow) => {
    qc.setQueryData<NotificationTemplateRow[]>(["notification-templates"], (old) => old?.map((t) => (t.kind === updated.kind ? updated : t)));
    qc.invalidateQueries({ queryKey: ["admin-overview"] });
    toast.success(msg);
    onClose();
  };
  const save = useMutation({ mutationFn: () => api.updateNotificationTemplate(row.kind, form), onSuccess: done("Template saved"), onError: (e) => setError(errorMessage(e)) });
  const reset = useMutation({ mutationFn: () => api.resetNotificationTemplate(row.kind), onSuccess: done("Template reset to the release wording"), onError: (e) => setError(errorMessage(e)) });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    for (const f of FIELDS) {
      const problem = templateFieldError(form[f.key], row.placeholders, row.maxLength[f.key], f.label);
      if (problem) return setError(problem);
    }
    setError(null);
    save.mutate();
  };

  return (
    <form onSubmit={submit} noValidate>
      <DialogHeader>
        <DialogTitle className="font-mono text-sm">{row.kind}</DialogTitle>
        <DialogDescription>
          Available placeholders: {row.placeholders.length ? row.placeholders.map((p) => `{${p}}`).join(" ") : "none"}
        </DialogDescription>
      </DialogHeader>
      <div className="mt-4 grid gap-3">
        {FIELDS.map((f) => (
          <div key={f.key} className="grid gap-1.5">
            <Label htmlFor={`tpl-${f.key}`} className="text-xs capitalize">{f.label}</Label>
            {f.multiline ? (
              <Textarea id={`tpl-${f.key}`} rows={4} maxLength={row.maxLength[f.key]} value={form[f.key]}
                onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className="text-sm" />
            ) : (
              <Input id={`tpl-${f.key}`} maxLength={row.maxLength[f.key]} value={form[f.key]}
                onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className="h-9 text-sm" />
            )}
            {form[f.key] !== row.default[f.key] && (
              <p className="text-[11px] text-muted-foreground">Release wording: <span className="font-mono">{row.default[f.key]}</span></p>
            )}
          </div>
        ))}
        {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      </div>
      <DialogFooter className="mt-5 gap-2 sm:justify-between">
        <Button type="button" variant="ghost" size="sm" className="gap-1.5" disabled={!row.customized || reset.isPending} onClick={() => reset.mutate()}>
          <RotateCcw className="h-3.5 w-3.5" /> {reset.isPending ? "Resetting…" : "Reset to default"}
        </Button>
        <div className="flex gap-2">
          <Button type="button" variant="outline" size="sm" onClick={onClose}>Cancel</Button>
          <Button type="submit" size="sm" className="bg-brand text-white hover:bg-brand/90" disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Save template"}
          </Button>
        </div>
      </DialogFooter>
    </form>
  );
}

export function ConfigTemplates() {
  const q = useQuery({ queryKey: ["notification-templates"], queryFn: api.getNotificationTemplates, staleTime: 60_000 });
  const [editing, setEditing] = useState<NotificationTemplateRow | null>(null);
  return (
    <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
      <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground"><Mail className="h-4 w-4 text-brand" /> Notification templates</h3>
      <p className="mt-0.5 text-[11px] text-muted-foreground">
        Placeholders in braces are filled in when a notification is sent. Security messages are locked. Changes are audited.
      </p>
      {q.isLoading && <Skeleton className="mt-3 h-32 w-full" />}
      {q.isError && <p role="alert" className="mt-3 text-xs text-danger">{errorMessage(q.error)}</p>}
      {q.data && q.data.length === 0 && <p className="mt-3 text-xs text-muted-foreground">No templates.</p>}
      <ul className="mt-3 max-h-96 space-y-2 overflow-y-auto scroll-slim">
        {(q.data ?? []).map((t) => (
          <li key={t.kind} className="flex items-start gap-2 rounded-lg border border-border/60 px-3 py-2">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <p className="font-mono text-[11px] text-muted-foreground">{t.kind}</p>
                {t.customized && <Badge className="bg-brand-soft px-1.5 py-0 text-[10px] text-brand">customized</Badge>}
                {t.locked && <Badge className="gap-1 bg-muted px-1.5 py-0 text-[10px] text-muted-foreground"><Lock className="h-2.5 w-2.5" /> locked</Badge>}
              </div>
              <p className="text-xs font-medium text-foreground">{t.title}</p>
              <p className="break-words text-[11px] text-muted-foreground">{t.body}</p>
            </div>
            {!t.locked && (
              <Button size="icon" variant="ghost" className="h-7 w-7 shrink-0" aria-label={`Edit ${t.kind} template`} onClick={() => setEditing(t)}>
                <Pencil className="h-3.5 w-3.5" />
              </Button>
            )}
          </li>
        ))}
      </ul>
      <Dialog open={editing !== null} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-w-lg">
          {editing && <TemplateEditor key={editing.kind} row={editing} onClose={() => setEditing(null)} />}
        </DialogContent>
      </Dialog>
    </div>
  );
}
