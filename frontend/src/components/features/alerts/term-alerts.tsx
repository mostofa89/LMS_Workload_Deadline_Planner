"use client";

// Feature F13 / FR-13 — Deadline Clash and Overload Detection

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { CardListSkeleton } from "@/components/common/card-list-skeleton";
import { PaginationBar } from "@/components/common/pagination-bar";
import { EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/contexts/auth-context";
import { api, ApiError, errorMessage } from "@/lib/api";
import { usePagination } from "@/lib/pagination";
import type { TermAlert } from "@/types";
import { TermAlertCard } from "./term-alert-card";

// ============================================================
// Deadline clashes and overloaded days or weeks of the whole term, per term. Students can hide an
// alert until this browser tab is closed; a moved deadline shows its alert again.
// ============================================================

const DAY = 86_400_000;

/** Includes the due dates, so a moved deadline raises its alert again. */
const keyOf = (alert: TermAlert) =>
  [alert.type, alert.date ?? alert.week_start, ...alert.assessments.map((a) => a.id + a.due_at)].join("|");

/** The last day an alert is about, as "YYYY-MM-DD" in the user's time zone. */
function lastDay(alert: TermAlert, localDate: (at: string | number) => string): string {
  if (alert.date) return alert.date;
  if (alert.week_start) return new Date(Date.parse(alert.week_start) + 6 * DAY).toISOString().slice(0, 10);
  return alert.assessments.map((a) => localDate(a.due_at)).sort().at(-1) ?? "";
}

export function TermAlerts() {
  const { user } = useAuth();
  const student = user?.role === "student";
  const timeZone = user?.timezone ?? "UTC";
  const storageKey = `dismissed-alerts:${user?.id}`;
  const [dismissed, setDismissed] = useState<string[]>(() => JSON.parse(sessionStorage.getItem(storageKey) ?? "[]"));
  const q = useQuery({ queryKey: ["term-alerts"], queryFn: api.getTermAlerts, retry: false });

  const save = (keys: string[]) => {
    sessionStorage.setItem(storageKey, JSON.stringify(keys));
    setDismissed(keys);
  };

  if (q.isLoading) return <CardListSkeleton count={3} />;
  if (!q.data) {
    if (q.error instanceof ApiError && q.error.code === "TERM_NOT_FOUND") {
      return <EmptyState icon={ShieldCheck} title="No active term" description={q.error.message} />;
    }
    return (
      <div className="space-y-3">
        <p role="alert" className="text-xs text-danger">{errorMessage(q.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void q.refetch()}>Try again</Button>
      </div>
    );
  }

  const localDate = (at: string | number) => new Intl.DateTimeFormat("sv-SE", { timeZone }).format(new Date(at));
  const today = localDate(Date.now());

  return (
    <div className="space-y-6">
      {q.data.terms.map((term) => {
        const past = term.alerts.filter((a) => lastDay(a, localDate) < today);
        const current = term.alerts.filter((a) => lastDay(a, localDate) >= today);
        const shown = current.filter((a) => !dismissed.includes(keyOf(a)));
        const hidden = current.length - shown.length;
        return (
          <section key={term.id} aria-label={`Alerts in ${term.code}`} className="space-y-3">
            <h2 className="text-[15px] font-semibold text-foreground">{term.code} <span className="font-normal text-muted-foreground">· {shown.length} active</span></h2>
            {shown.length ? (
              <AlertList
                alerts={shown} timeZone={timeZone} showAffected={!student}
                onDismiss={student ? (a) => save([...dismissed, keyOf(a)]) : undefined}
              />
            ) : (
              <EmptyState icon={ShieldCheck} title={hidden ? "You dismissed every current alert" : "No clashes detected"} />
            )}
            {hidden > 0 && <Button variant="outline" size="sm" className="bg-card" onClick={() => save([])}>Show {hidden} dismissed</Button>}
            {past.length > 0 && (
              <details className="rounded-xl border border-border/70 bg-card p-4">
                <summary className="cursor-pointer text-xs font-medium text-muted-foreground">Earlier this term ({past.length})</summary>
                <div className="mt-3"><AlertList alerts={past} timeZone={timeZone} showAffected={!student} /></div>
              </details>
            )}
          </section>
        );
      })}
    </div>
  );
}

function AlertList({ alerts, timeZone, showAffected, onDismiss }: {
  alerts: TermAlert[]; timeZone: string; showAffected: boolean; onDismiss?: (alert: TermAlert) => void;
}) {
  const paged = usePagination(alerts);
  return (
    <>
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {paged.items.map((a) => (
          <TermAlertCard key={keyOf(a)} alert={a} timeZone={timeZone} showAffected={showAffected} onDismiss={onDismiss && (() => onDismiss(a))} />
        ))}
      </div>
      <PaginationBar {...paged} onPageChange={paged.setPage} noun="alerts" />
    </>
  );
}
