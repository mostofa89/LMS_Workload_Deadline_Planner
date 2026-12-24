"use client";

// Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import {
  CalendarClock, CheckCheck, Clock, Loader2, RefreshCw, Settings2, Sparkles, Target,
} from "lucide-react";
import { toast } from "sonner";
import { SectionTitle } from "@/components/common/page-header";
import { EmptyState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Slider } from "@/components/ui/slider";
import { api, errorMessage, type PlanRegenerateResult } from "@/lib/api";
import type { PlannerPreferences, StudyBlock } from "@/types";
import { cn } from "@/lib/utils";
import { StudyBlockCard } from "./study-block-card";
import { DEFAULT_PLANNER_PREFERENCES, blockHours, dayKey, fmtDateFull, fmtDateTime, fmtHour, hoursToHM, hmToHours } from "./planner-utils";

/** Deterministically insert AI recharge breaks after long deep-work blocks */
function withBreakBlocks(blocks: StudyBlock[]): StudyBlock[] {
  const sorted = [...blocks].sort((a, b) => a.startTime.localeCompare(b.startTime));
  const result: StudyBlock[] = [];
  for (const b of sorted) {
    result.push(b);
    if (b.type !== "break" && blockHours(b.startTime, b.endTime) >= 2) {
      const end = hoursToHM(hmToHours(b.endTime) + 0.25);
      result.push({
        id: `br-${b.id}`, taskId: b.taskId, taskTitle: "Recharge break", courseId: b.courseId,
        courseCode: b.courseCode, courseColor: b.courseColor, date: b.date,
        startTime: b.endTime, endTime: end, type: "break", priority: "low",
        aiGenerated: true, accepted: false, completed: false,
      });
    }
  }
  return result;
}

const DIFFICULTY_OPTIONS: { value: PlannerPreferences["difficultyPreference"]; label: string; hint: string }[] = [
  { value: "deadline_order", label: "Deadline order", hint: "Closest due dates first" },
  { value: "difficulty_first", label: "Difficulty first", hint: "Hardest tasks while fresh" },
  { value: "balanced", label: "Balanced", hint: "Mix intensity across the week" },
];

export function SmartPlanner() {
  const queryClient = useQueryClient();
  const [prefs, setPrefs] = useState<PlannerPreferences>(DEFAULT_PLANNER_PREFERENCES);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [lastRun, setLastRun] = useState<PlanRegenerateResult | null>(null);

  const blocksQ = useQuery({ queryKey: ["study-blocks"], queryFn: () => api.getStudyBlocks() });
  const assignmentsQ = useQuery({ queryKey: ["assignments"], queryFn: () => api.getAssignments() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses });
  const courses = coursesQ.data ?? [];

  const blocks = useMemo(() => (blocksQ.data ? withBreakBlocks(blocksQ.data) : []), [blocksQ.data]);

  // The planning route reports what it kept (accepted or moved blocks are preserved) and any effort it
  // couldn't fit before the deadlines, so the student can act on it (F14).
  const generateMut = useMutation({
    mutationFn: () => api.regenerateStudyPlan(),
    onSuccess: async (result) => {
      setLastRun(result);
      await queryClient.invalidateQueries({ queryKey: ["study-blocks"] });
      toast.success("Study plan generated", {
        description: `${result.created} new block${result.created === 1 ? "" : "s"}, ${result.kept} kept.${result.unscheduled.length ? " Some work didn't fit — see below." : ""}`,
      });
    },
    onError: (e) => toast.error("Could not generate a plan", { description: errorMessage(e) }),
  });

  const patchBlocks = (updater: (prev: StudyBlock[]) => StudyBlock[]) => {
    queryClient.setQueryData<StudyBlock[]>(["study-blocks"], (prev) => updater(prev ?? []));
  };

  const acceptBlock = async (block: StudyBlock) => {
    setBusyId(block.id);
    try {
      if (!block.id.startsWith("br-")) await api.acceptStudyBlock(block.id);
      patchBlocks((prev) => prev.map((b) => (b.id === block.id ? { ...b, accepted: true } : b)));
      toast.success("Block confirmed", { description: `${block.taskTitle} locked into your schedule.` });
    } catch (e) {
      toast.error("Couldn't confirm the block", { description: errorMessage(e) });
    } finally {
      setBusyId(null);
    }
  };

  const deleteBlock = async (block: StudyBlock) => {
    setBusyId(block.id);
    try {
      if (!block.id.startsWith("br-")) await api.deleteStudyBlock(block.id);
      patchBlocks((prev) => prev.filter((b) => b.id !== block.id));
      toast.info("Block removed from the plan");
    } catch (e) {
      toast.error("Couldn't remove the block", { description: errorMessage(e) });
    } finally {
      setBusyId(null);
    }
  };

  // Moving a block is saved on the server; a moved block is kept when the plan is regenerated.
  const editBlockTime = async (block: StudyBlock, startTime: string, endTime: string) => {
    if (block.id.startsWith("br-")) {
      patchBlocks((prev) => prev.map((b) => (b.id === block.id ? { ...b, startTime, endTime } : b)));
      return;
    }
    if (endTime <= startTime) {
      toast.error("The block must end after it starts.");
      return;
    }
    setBusyId(block.id);
    try {
      await api.moveStudyBlock(block.id, dayKey(block.date), startTime, endTime);
      patchBlocks((prev) => prev.map((b) => (b.id === block.id ? { ...b, startTime, endTime, aiGenerated: false } : b)));
      toast.success("Block moved — it will be kept when you regenerate");
    } catch (e) {
      toast.error("Couldn't move the block", { description: errorMessage(e) });
    } finally {
      setBusyId(null);
    }
  };

  const acceptAll = async () => {
    const unaccepted = blocks.filter((b) => !b.accepted && !b.id.startsWith("br-"));
    if (unaccepted.length === 0) return;
    setBusyId("*");
    try {
      await Promise.all(unaccepted.map((b) => api.acceptStudyBlock(b.id)));
      patchBlocks((prev) => prev.map((b) => ({ ...b, accepted: true })));
      toast.success(`${unaccepted.length} blocks confirmed`, { description: "Your week is now committed — good luck!" });
    } catch (e) {
      toast.error("Couldn't confirm every block", { description: errorMessage(e) });
      queryClient.invalidateQueries({ queryKey: ["study-blocks"] });
    } finally {
      setBusyId(null);
    }
  };

  // Next 5 days grouping
  const days = useMemo(() => {
    return Array.from({ length: 5 }, (_, i) => {
      const d = new Date();
      d.setDate(d.getDate() + i);
      return d;
    });
  }, []);

  const blocksByDay = useMemo(() => {
    const map = new Map<string, StudyBlock[]>();
    days.forEach((d) => map.set(dayKey(d), []));
    blocks.forEach((b) => {
      const key = dayKey(b.date);
      if (map.has(key)) map.get(key)!.push(b);
    });
    map.forEach((list) => list.sort((a, b) => a.startTime.localeCompare(b.startTime)));
    return map;
  }, [blocks, days]);

  // Summary stats
  const summary = useMemo(() => {
    const pending = (assignmentsQ.data ?? []).filter((a) => a.status === "pending");
    const totalPending = pending.reduce((s, a) => s + a.estimatedHours, 0);
    const coveredIds = new Set(blocks.filter((b) => b.type !== "break").map((b) => b.taskId));
    const coveredHours = pending.filter((a) => coveredIds.has(a.id)).reduce((s, a) => s + a.estimatedHours, 0);
    const plannedHours = blocks.reduce((s, b) => s + blockHours(b.startTime, b.endTime), 0);
    return {
      plannedHours: Math.round(plannedHours * 10) / 10,
      coverage: totalPending > 0 ? Math.round((coveredHours / totalPending) * 100) : 0,
      unaccepted: blocks.filter((b) => !b.accepted).length,
    };
  }, [blocks, assignmentsQ.data]);

  const upcomingDeadlines = useMemo(
    () =>
      (assignmentsQ.data ?? [])
        .filter((a) => a.status === "pending")
        .sort((a, b) => new Date(a.dueAt).getTime() - new Date(b.dueAt).getTime())
        .slice(0, 5),
    [assignmentsQ.data],
  );

  const toggleCourse = (id: string) => {
    setPrefs((p) => ({
      ...p,
      priorityCourseIds: p.priorityCourseIds.includes(id)
        ? p.priorityCourseIds.filter((c) => c !== id)
        : [...p.priorityCourseIds, id],
    }));
  };

  const dayLabel = (d: Date, i: number) => (i === 0 ? "Today" : i === 1 ? "Tomorrow" : fmtDateFull(d));

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-5">
      {/* ── Preference form ─────────────────────────────── */}
      <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card lg:col-span-2">
        <SectionTitle titleClassName="text-sm"
          title="Planner preferences"
          description="Tune how the AI distributes your study time"
          actions={<Settings2 className="h-4 w-4 text-muted-foreground" />}
        />

        <div className="space-y-5">
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label className="text-xs font-medium">Available hours / day</Label>
              <span className="rounded-md bg-brand-soft px-1.5 py-0.5 text-[11px] font-semibold text-brand">{prefs.availableHoursPerDay}h</span>
            </div>
            <Slider
              value={[prefs.availableHoursPerDay]}
              onValueChange={([v]) => setPrefs((p) => ({ ...p, availableHoursPerDay: v }))}
              min={1} max={12} step={1}
              aria-label="Available hours per day"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label className="text-xs font-medium">Daily max hours</Label>
              <span className="rounded-md bg-purple-soft px-1.5 py-0.5 text-[11px] font-semibold text-purple">{prefs.dailyMaxHours}h</span>
            </div>
            <Slider
              value={[prefs.dailyMaxHours]}
              onValueChange={([v]) => setPrefs((p) => ({ ...p, dailyMaxHours: v }))}
              min={1} max={12} step={1}
              aria-label="Daily max hours"
            />
          </div>

          <div className="space-y-2">
            <Label className="text-xs font-medium">Preferred study time</Label>
            <Select
              value={prefs.preferredStudyTime}
              onValueChange={(v) => setPrefs((p) => ({ ...p, preferredStudyTime: v as PlannerPreferences["preferredStudyTime"] }))}
            >
              <SelectTrigger className="w-full text-xs"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="morning">Morning · 6am – 12pm</SelectItem>
                <SelectItem value="afternoon">Afternoon · 12pm – 5pm</SelectItem>
                <SelectItem value="evening">Evening · 5pm – 10pm</SelectItem>
                <SelectItem value="night">Night · 10pm – 1am</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2">
            <Label className="text-xs font-medium">Course priorities</Label>
            <div className="flex flex-wrap gap-1.5">
              {courses.map((c) => {
                const active = prefs.priorityCourseIds.includes(c.id);
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => toggleCourse(c.id)}
                    aria-pressed={active}
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium transition-all",
                      active ? "border-brand bg-brand-soft text-brand" : "border-border bg-background text-muted-foreground hover:border-brand/40 hover:text-foreground",
                    )}
                  >
                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: c.color }} />
                    {c.code}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-2">
            <Label className="text-xs font-medium">Scheduling strategy</Label>
            <RadioGroup
              value={prefs.difficultyPreference}
              onValueChange={(v) => setPrefs((p) => ({ ...p, difficultyPreference: v as PlannerPreferences["difficultyPreference"] }))}
              className="gap-2"
            >
              {DIFFICULTY_OPTIONS.map((opt) => (
                <div key={opt.value} className="flex items-start gap-2.5 rounded-lg border border-border/60 px-3 py-2 has-[[data-state=checked]]:border-brand has-[[data-state=checked]]:bg-brand-soft/50">
                  <RadioGroupItem value={opt.value} id={opt.value} className="mt-0.5" />
                  <div>
                    <label htmlFor={opt.value} className="cursor-pointer text-xs font-medium text-foreground">{opt.label}</label>
                    <p className="text-[11px] text-muted-foreground">{opt.hint}</p>
                  </div>
                </div>
              ))}
            </RadioGroup>
          </div>

          <div className="space-y-1.5 border-t border-border/60 pt-3">
            <Label className="text-xs font-medium">Upcoming deadlines</Label>
            <div className="max-h-36 space-y-1 overflow-y-auto scroll-slim pr-1">
              {assignmentsQ.isLoading
                ? Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-8 w-full" />)
                : upcomingDeadlines.map((a) => (
                    <div key={a.id} className="flex items-center justify-between gap-2 rounded-md bg-muted/50 px-2 py-1.5 text-[11px]">
                      <span className="flex min-w-0 items-center gap-1.5">
                        <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: a.courseColor }} />
                        <span className="truncate text-foreground">{a.title}</span>
                      </span>
                      <span className="whitespace-nowrap font-medium text-muted-foreground">{fmtDateTime(a.dueAt)}</span>
                    </div>
                  ))}
            </div>
          </div>

          <Button
            className="w-full gap-2 bg-brand text-white hover:bg-brand/90"
            disabled={generateMut.isPending}
            onClick={() => generateMut.mutate()}
          >
            {generateMut.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
            {generateMut.isPending ? "Generating…" : "Generate Plan"}
          </Button>
        </div>
      </div>

      {lastRun && (lastRun.unscheduled.length > 0 || lastRun.notes.length > 0) && (
        <div role="status" className="rounded-xl border border-warning/40 bg-warning-soft p-4 text-xs lg:col-span-3">
          {lastRun.unscheduled.length > 0 && (
            <>
              <p className="font-semibold text-warning">Not enough study time before these deadlines</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-5 text-foreground">
                {lastRun.unscheduled.map((u) => <li key={u.assessment_id}>{u.title || "A task"}: {hoursToHM(u.hours)} couldn&apos;t be scheduled</li>)}
              </ul>
              <p className="mt-1 text-muted-foreground">Widen your study window or days in Settings, request an extension, or plan extra time yourself.</p>
            </>
          )}
          {lastRun.notes.map((n) => <p key={n} className="mt-1 text-muted-foreground">{n}</p>)}
        </div>
      )}

      {/* ── Generated schedule ──────────────────────────── */}
      <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card lg:col-span-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-foreground">Generated schedule</h3>
            <p className="mt-0.5 text-xs text-muted-foreground">Next 5 days · accept blocks to confirm them</p>
          </div>
          {blocks.length > 0 && !generateMut.isPending && (
            <div className="flex items-center gap-1.5">
              <Button variant="outline" size="sm" className="h-7 gap-1.5 bg-card text-[11px]" onClick={() => generateMut.mutate()}>
                <RefreshCw className="h-3 w-3" /> Regenerate
              </Button>
              <Button
                size="sm"
                disabled={summary.unaccepted === 0 || busyId === "*"}
                className="h-7 gap-1.5 bg-brand text-white text-[11px] hover:bg-brand/90"
                onClick={acceptAll}
              >
                {busyId === "*" ? <Loader2 className="h-3 w-3 animate-spin" /> : <CheckCheck className="h-3 w-3" />}
                Accept all{summary.unaccepted > 0 ? ` (${summary.unaccepted})` : ""}
              </Button>
            </div>
          )}
        </div>

        {/* Summary chips */}
        {blocks.length > 0 && !generateMut.isPending && (
          <div className="mt-3 flex flex-wrap gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-brand-soft px-2.5 py-1 text-[11px] font-semibold text-brand">
              <Clock className="h-3 w-3" /> {fmtHour(summary.plannedHours)} planned
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-info-soft px-2.5 py-1 text-[11px] font-semibold text-info">
              <Target className="h-3 w-3" /> {summary.coverage}% pending coverage
            </span>
          </div>
        )}

        <div className="mt-4 max-h-[620px] space-y-4 overflow-y-auto scroll-slim pr-0.5">
          <AnimatePresence mode="wait">
            {generateMut.isPending ? (
              <motion.div key="loading" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="space-y-4">
                <div className="relative overflow-hidden rounded-lg bg-purple-soft px-4 py-3">
                  <motion.div
                    className="absolute inset-y-0 w-1/3 bg-gradient-to-r from-transparent via-white/70 to-transparent"
                    animate={{ x: ["-130%", "330%"] }}
                    transition={{ repeat: Infinity, duration: 1.2, ease: "easeInOut" }}
                  />
                  <p className="relative flex items-center gap-2 text-xs font-semibold text-purple">
                    <Sparkles className="h-3.5 w-3.5 animate-pulse" />
                    AI analyzing workload patterns…
                  </p>
                </div>
                {[0, 1].map((g) => (
                  <div key={g} className="space-y-2">
                    <Skeleton className="h-4 w-32" />
                    {[0, 1].map((r) => (
                      <Skeleton key={r} className="h-16 w-full rounded-lg" />
                    ))}
                  </div>
                ))}
              </motion.div>
            ) : blocks.length === 0 ? (
              <motion.div key="empty" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                <EmptyState
                  icon={CalendarClock}
                  title="No study blocks planned"
                  description="Set your preferences and let the AI build a balanced schedule around your deadlines and capacity."
                  action={
                    <Button className="gap-2 bg-brand text-white hover:bg-brand/90" onClick={() => generateMut.mutate()}>
                      <Sparkles className="h-4 w-4" /> Generate Plan
                    </Button>
                  }
                />
              </motion.div>
            ) : (
              <motion.div key="plan" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="space-y-4">
                {days.map((d, i) => {
                  const list = blocksByDay.get(dayKey(d)) ?? [];
                  if (list.length === 0) return null;
                  const dayHours = list.reduce((s, b) => s + blockHours(b.startTime, b.endTime), 0);
                  return (
                    <div key={dayKey(d)}>
                      <div className="mb-1.5 flex items-center justify-between">
                        <p className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                          {i === 0 && <span className="rounded-full bg-brand px-1.5 py-px text-[9px] font-bold uppercase text-white">Today</span>}
                          {dayLabel(d, i)}
                        </p>
                        <span className="text-[11px] font-medium text-muted-foreground">{fmtHour(Math.round(dayHours * 10) / 10)} planned</span>
                      </div>
                      <div className="space-y-2">
                        {list.map((b) => (
                          <StudyBlockCard
                            key={b.id}
                            block={b}
                            busy={busyId === b.id || busyId === "*"}
                            onAccept={acceptBlock}
                            onDelete={deleteBlock}
                            onEditTime={editBlockTime}
                          />
                        ))}
                      </div>
                    </div>
                  );
                })}
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}
