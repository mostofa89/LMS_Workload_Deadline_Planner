"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { RotateCcw, Search, Settings2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage, type SettingRow } from "@/lib/api";
import { parseSettingInput, settingKind } from "@/lib/config-helpers";

// ============================================================
// Admin — every institution setting (GET/PUT/DELETE /admin/settings). Covers what the threshold cards
// don't: reminder offsets, weekend days, study-plan buffer, sign-up switches and email domains,
// guardian field ceiling, risk and escalation rules, retry timing, and more. The server validates
// each value against its type and audits the change with before/after values. "Reset" restores the
// built-in default. Notification wording has its own editor and is not listed here.
// ============================================================

const HIDDEN = new Set(["notifications.templates"]);

function asText(v: unknown) {
  return typeof v === "string" ? JSON.stringify(v) : JSON.stringify(v, null, 2);
}

function SettingEditor({ row }: { row: SettingRow }) {
  const qc = useQueryClient();
  const kind = settingKind(row.default);
  const [text, setText] = useState(kind === "boolean" ? String(row.value) : kind === "number" ? String(row.value) : asText(row.value));
  const [error, setError] = useState<string | null>(null);
  const original = kind === "json" ? asText(row.value) : String(row.value);
  const dirty = text !== original;

  const onDone = (msg: string) => (updated: SettingRow) => {
    qc.setQueryData<SettingRow[]>(["admin-settings"], (old) => old?.map((s) => (s.key === updated.key ? updated : s)));
    qc.invalidateQueries({ queryKey: ["system-thresholds"] });
    setText(kind === "json" ? asText(updated.value) : String(updated.value));
    setError(null);
    toast.success(msg, { description: row.key });
  };
  const save = useMutation({
    mutationFn: (value: unknown) => api.updateSetting(row.key, value),
    onSuccess: onDone("Setting saved"),
    onError: (e) => setError(errorMessage(e)),
  });
  const reset = useMutation({
    mutationFn: () => api.resetSetting(row.key),
    onSuccess: onDone("Setting reset to default"),
    onError: (e) => setError(errorMessage(e)),
  });

  const submit = (next = text) => {
    const parsed = parseSettingInput(kind, next);
    if (parsed.error) return setError(parsed.error);
    setError(null);
    save.mutate(parsed.value);
  };

  const id = `setting-${row.key.replace(/\W/g, "-")}`;
  return (
    <li className="rounded-lg border border-border/60 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <label htmlFor={id} className="break-all font-mono text-[11px] font-semibold text-foreground">{row.key}</label>
            {row.overridden && <Badge className="bg-brand-soft px-1.5 py-0 text-[10px] text-brand">changed</Badge>}
          </div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">{row.description}</p>
        </div>
        {kind === "boolean" && (
          <Switch id={id} checked={text === "true"} disabled={save.isPending}
            onCheckedChange={(c) => { setText(String(c)); submit(String(c)); }} />
        )}
      </div>
      {kind !== "boolean" && (
        <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-start">
          {kind === "number" ? (
            <Input id={id} type="number" value={text} onChange={(e) => setText(e.target.value)} className="h-8 bg-card text-xs sm:w-40" />
          ) : (
            <Textarea id={id} value={text} rows={Math.min(8, text.split("\n").length)} spellCheck={false}
              onChange={(e) => setText(e.target.value)} className="min-h-0 flex-1 bg-card font-mono text-[11px]" />
          )}
          <Button size="sm" className="h-8 bg-brand text-xs text-white hover:bg-brand/90" disabled={!dirty || save.isPending} onClick={() => submit()}>
            {save.isPending ? "Saving…" : "Save"}
          </Button>
        </div>
      )}
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
        <p className="break-all text-[10px] text-muted-foreground">Default: <span className="font-mono">{JSON.stringify(row.default)}</span></p>
        {row.overridden && (
          <Button size="sm" variant="ghost" className="h-6 gap-1 px-2 text-[11px]" disabled={reset.isPending} onClick={() => reset.mutate()}>
            <RotateCcw className="h-3 w-3" /> {reset.isPending ? "Resetting…" : "Reset"}
          </Button>
        )}
      </div>
      {error && <p role="alert" className="mt-1 text-xs text-danger">{error}</p>}
    </li>
  );
}

export function ConfigSettings() {
  const q = useQuery({ queryKey: ["admin-settings"], queryFn: api.getSettings });
  const [filter, setFilter] = useState("");
  const rows = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return (q.data ?? []).filter((s) => !HIDDEN.has(s.key) && (!f || s.key.includes(f) || s.description.toLowerCase().includes(f)));
  }, [q.data, filter]);

  return (
    <section aria-labelledby="all-settings" className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 id="all-settings" className="flex items-center gap-2 text-sm font-semibold text-foreground"><Settings2 className="h-4 w-4 text-brand" /> All settings</h3>
          <p className="mt-0.5 text-[11px] text-muted-foreground">Every institution setting, validated by the server and audited with before/after values.</p>
        </div>
        <div className="relative w-full sm:w-56">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
          <Input aria-label="Filter settings" placeholder="Filter, e.g. reminders" value={filter} onChange={(e) => setFilter(e.target.value)} className="h-8 bg-card pl-8 text-xs" />
        </div>
      </div>
      {q.isLoading && <Skeleton className="mt-3 h-40 w-full" />}
      {q.isError && <p role="alert" className="mt-3 text-xs text-danger">{errorMessage(q.error)}</p>}
      {q.data && rows.length === 0 && <p className="mt-3 text-xs text-muted-foreground">No settings match “{filter}”.</p>}
      <ul className="mt-3 max-h-[36rem] space-y-2 overflow-y-auto scroll-slim">
        {rows.map((s) => <SettingEditor key={`${s.key}:${JSON.stringify(s.value)}`} row={s} />)}
      </ul>
    </section>
  );
}
