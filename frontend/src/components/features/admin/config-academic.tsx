"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { CalendarRange } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage } from "@/lib/api";

// ============================================================
// Admin — academic calendar summary (GET /app/terms). Changes are made on Terms & holidays.
// ============================================================

export function ConfigAcademic() {
  const q = useQuery({ queryKey: ["terms"], queryFn: api.getTerms });
  return (
    <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
      <div className="flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground"><CalendarRange className="h-4 w-4 text-brand" /> Academic calendar</h3>
        <Button asChild size="sm" variant="outline" className="h-7 bg-card text-[11px]"><Link href="/terms">Manage</Link></Button>
      </div>
      {q.isLoading && <Skeleton className="mt-3 h-32 w-full" />}
      {q.isError && <p className="mt-3 text-xs text-danger">{errorMessage(q.error)}</p>}
      {q.data && (
        <div className="mt-3 space-y-3 text-xs">
          <ul className="space-y-1.5">
            {q.data.terms.map((t) => (
              <li key={t.id} className="flex justify-between gap-2 rounded-lg bg-muted/50 px-3 py-1.5">
                <span className="font-medium">{t.name}</span>
                <span className="text-muted-foreground">{t.start} → {t.end} · {t.status}</span>
              </li>
            ))}
            {q.data.terms.length === 0 && <li className="text-muted-foreground">No terms yet.</li>}
          </ul>
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Holidays</p>
          <ul className="space-y-1">
            {q.data.holidays.map((h) => <li key={h.id} className="flex justify-between"><span>{h.name}</span><span className="text-muted-foreground">{h.start}</span></li>)}
            {q.data.holidays.length === 0 && <li className="text-muted-foreground">No holidays recorded.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
