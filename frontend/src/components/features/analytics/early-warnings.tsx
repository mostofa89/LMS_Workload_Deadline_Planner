"use client";

// Feature F22 / FR-22 — At-Risk Student Early Warning

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { UserSearch } from "lucide-react";
import { ChartCard } from "@/components/charts/chart-card";
import { DonutChart, SimpleLegend } from "@/components/charts/charts";
import { StatusBadge, type BadgeTone } from "@/components/common/badges";
import { PaginationBar } from "@/components/common/pagination-bar";
import { SearchInput } from "@/components/common/search-input";
import { EmptyState, TableSkeleton } from "@/components/common/states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useAuth } from "@/contexts/auth-context";
import { api, errorMessage } from "@/lib/api";
import { usePagination } from "@/lib/pagination";
import { cn } from "@/lib/utils";
import type { EarlyWarning } from "@/types";

// ============================================================
// Early warning scores with the reasons behind them. For human review only: they never decide
// grades. The server decides which students the caller may see and records every request.
// ============================================================

const LEVELS = {
  High: { tone: "danger", bar: "bg-danger", color: "var(--danger)" },
  Medium: { tone: "warning", bar: "bg-warning", color: "var(--warning)" },
  Low: { tone: "success", bar: "bg-success", color: "var(--success)" },
  Unscored: { tone: "neutral", bar: "bg-muted", color: "var(--muted-foreground)" },
} satisfies Record<string, { tone: BadgeTone; bar: string; color: string }>;
type Level = keyof typeof LEVELS;

const levelOf = (s: EarlyWarning): Level => s.level ?? "Unscored";

function Score({ student }: { student: EarlyWarning }) {
  if (student.score === null) return <span className="text-xs text-muted-foreground">Not enough data</span>;
  return (
    <div className="flex min-w-[150px] items-center gap-2">
      <span className="w-6 text-xs font-semibold tabular-nums text-foreground">{student.score}</span>
      <div className="h-1.5 w-24 overflow-hidden rounded-full bg-muted">
        <div className={cn("h-full rounded-full", LEVELS[levelOf(student)].bar)} style={{ width: `${student.score}%` }} />
      </div>
      <span className="rounded bg-muted px-1 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-muted-foreground">
        {student.scoring_method === "rules" ? "Rules" : "Model"}
      </span>
    </div>
  );
}

export function EarlyWarnings() {
  const { user } = useAuth();
  const [search, setSearch] = useState("");
  const [level, setLevel] = useState<Level | "all">("all");
  const [open, setOpen] = useState<EarlyWarning | null>(null);
  const q = useQuery({ queryKey: ["early-warnings"], queryFn: api.getEarlyWarnings, retry: false, staleTime: 300_000 });

  // Students see their own score. Staff who also study here see only the students they support.
  const students = (q.data?.students ?? []).filter((s) => user?.role === "student" || s.student_id !== user?.id);
  const shown = students.filter(
    (s) => (level === "all" || levelOf(s) === level) && s.name.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const paged = usePagination(shown, `${search}|${level}`);

  if (q.isLoading) return <TableSkeleton />;
  if (!q.data) {
    return (
      <div className="space-y-3">
        <p role="alert" className="text-xs text-danger">{errorMessage(q.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void q.refetch()}>Try again</Button>
      </div>
    );
  }

  const fmtTime = (at: string) =>
    new Intl.DateTimeFormat("en-GB", { timeZone: user?.timezone ?? "UTC", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(at));
  const counts = (Object.keys(LEVELS) as Level[]).map((name) => ({
    name, color: LEVELS[name].color, value: students.filter((s) => levelOf(s) === name).length,
  }));

  return (
    <div className="space-y-4">
      <Alert className="border-warning/40 bg-warning-soft">
        <AlertDescription className="text-xs text-foreground">
          For human review only. These scores never decide grades.
          {user?.role === "student" ? " Your instructors and advisor can help you." : " Talk to the student before drawing conclusions."}
        </AlertDescription>
      </Alert>
      <div className="grid items-start gap-4 lg:grid-cols-3">
        <section aria-label="Students" className="rounded-xl border border-border/70 bg-card p-4 shadow-card lg:col-span-2">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <SearchInput value={search} onChange={setSearch} placeholder="Search by name" className="min-w-48 flex-1" />
            <Select value={level} onValueChange={(v) => setLevel(v as Level | "all")}>
              <SelectTrigger className="h-9 w-36 text-xs" aria-label="Risk level"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All levels</SelectItem>
                {Object.keys(LEVELS).map((name) => <SelectItem key={name} value={name}>{name}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
          {shown.length === 0 ? (
            <EmptyState icon={UserSearch} title={students.length ? "No student matches this search" : "You have no students to review"} />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Student</TableHead>
                  <TableHead>Score</TableHead>
                  <TableHead>Level</TableHead>
                  <TableHead>Last LMS data</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {paged.items.map((s) => (
                  <TableRow key={s.student_id}>
                    <TableCell>
                      <button type="button" onClick={() => setOpen(s)} className="text-xs font-semibold text-foreground hover:text-brand hover:underline">{s.name}</button>
                    </TableCell>
                    <TableCell><Score student={s} /></TableCell>
                    <TableCell><StatusBadge tone={LEVELS[levelOf(s)].tone}>{levelOf(s)}</StatusBadge></TableCell>
                    <TableCell className="text-xs text-muted-foreground">{s.last_observed_at ? fmtTime(s.last_observed_at) : "None"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          <PaginationBar {...paged} onPageChange={paged.setPage} noun="students" />
        </section>
        <ChartCard title="Risk levels" description={`Deadlines from ${fmtTime(q.data.since)} to ${fmtTime(q.data.as_of)}`}>
          <DonutChart data={counts.filter((c) => c.value > 0)} height={200} />
          <SimpleLegend items={counts.map((c) => ({ label: c.name, color: c.color, value: String(c.value) }))} />
        </ChartCard>
      </div>
      <Dialog open={!!open} onOpenChange={(o) => !o && setOpen(null)}>
        {open && <WarningDetails student={open} />}
      </Dialog>
    </div>
  );
}

function WarningDetails({ student }: { student: EarlyWarning }) {
  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>{student.name}</DialogTitle>
        <DialogDescription>
          For human review only. Data available: {student.available_signals.join(", ").replaceAll("_", " ") || "none"}.
        </DialogDescription>
      </DialogHeader>
      <div className="flex flex-wrap items-center gap-3">
        <Score student={student} />
        <StatusBadge tone={LEVELS[levelOf(student)].tone}>{levelOf(student)}</StatusBadge>
      </div>
      <section>
        <h3 className="text-sm font-semibold text-foreground">Why</h3>
        {student.reasons.length ? (
          <ul className="mt-1.5 space-y-1.5">
            {student.reasons.map((r) => (
              <li key={r.signal} className="flex justify-between gap-3 text-xs">
                <span className="text-foreground">{r.explanation}</span>
                <span className="shrink-0 text-muted-foreground">{r.points} points</span>
              </li>
            ))}
          </ul>
        ) : <p className="mt-1 text-xs text-muted-foreground">No warning signs in the recorded data.</p>}
      </section>
      {student.suggested_actions.length > 0 && (
        <section>
          <h3 className="text-sm font-semibold text-foreground">Suggested next steps</h3>
          <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-foreground">
            {student.suggested_actions.map((a) => <li key={a}>{a}</li>)}
          </ul>
        </section>
      )}
    </DialogContent>
  );
}
