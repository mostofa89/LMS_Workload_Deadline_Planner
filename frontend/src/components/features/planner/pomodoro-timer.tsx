"use client";

// Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Coffee, Loader2, Pause, Play, Square, Timer } from "lucide-react";
import { toast } from "sonner";
import { ProgressRing } from "@/components/common/progress-ring";
import { SectionTitle } from "@/components/common/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { dayKey } from "./planner-utils";

const FOCUS_SECONDS = 25 * 60;
const BREAK_SECONDS = 5 * 60;
const FOCUS_COLOR = "#1A56DB";
const BREAK_COLOR = "#10B981";

type Mode = "focus" | "break";
type RunState = "idle" | "running" | "paused";

export function PomodoroTimer() {
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<Mode>("focus");
  const [runState, setRunState] = useState<RunState>("idle");
  const [secondsLeft, setSecondsLeft] = useState(FOCUS_SECONDS);
  const [taskId, setTaskId] = useState<string>("");
  const remainingRef = useRef(FOCUS_SECONDS);

  const assignmentsQ = useQuery({ queryKey: ["assignments"], queryFn: () => api.getAssignments() });
  const pending = useMemo(() => (assignmentsQ.data ?? []).filter((a) => a.status === "pending"), [assignmentsQ.data]);

  const logMut = useMutation({
    mutationFn: api.logTimerSession,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["timer-sessions"] }),
  });
  const { mutate: logSession } = logMut;

  const total = mode === "focus" ? FOCUS_SECONDS : BREAK_SECONDS;
  const accent = mode === "focus" ? FOCUS_COLOR : BREAK_COLOR;
  const minutes = Math.floor(secondsLeft / 60);
  const seconds = secondsLeft % 60;

  const selected = pending.find((a) => a.id === taskId);

  const switchMode = (next: Mode) => {
    const dur = next === "focus" ? FOCUS_SECONDS : BREAK_SECONDS;
    remainingRef.current = dur;
    setMode(next);
    setRunState("idle");
    setSecondsLeft(dur);
  };

  // Completion runs inside the interval callback (external system event),
  // so state updates here do not cascade synchronously within an effect.
  const handleComplete = useCallback(() => {
    setRunState("idle");
    if (mode === "focus") {
      if (selected) {
        logSession({
          taskId: selected.id, taskTitle: selected.title, courseCode: selected.courseCode,
          date: new Date().toISOString(), minutes: 25, mode: "focus", completed: true,
        });
      }
      toast.success("Focus session complete — take a 5 min break", {
        description: selected ? `Logged 25 min against “${selected.title}”.` : "Session logged.",
      });
      switchMode("break");
    } else {
      toast.info("Break finished — ready for the next focus block?");
      switchMode("focus");
    }
  }, [mode, selected, logSession]);

  // Countdown state machine — ticks via ref, fires completion at zero
  useEffect(() => {
    if (runState !== "running") return;
    const id = setInterval(() => {
      remainingRef.current -= 1;
      if (remainingRef.current <= 0) {
        remainingRef.current = 0;
        setSecondsLeft(0);
        clearInterval(id);
        handleComplete();
      } else {
        setSecondsLeft(remainingRef.current);
      }
    }, 1000);
    return () => clearInterval(id);
  }, [runState, handleComplete]);

  const start = () => {
    if (!selected) {
      toast.error("Select a task first", { description: "Focus time is logged against the chosen assignment." });
      return;
    }
    setRunState("running");
  };

  const stop = () => {
    remainingRef.current = total;
    setRunState("idle");
    setSecondsLeft(total);
  };

  const progress = ((total - secondsLeft) / total) * 100;

  // Manual entry state
  const [manualDate, setManualDate] = useState(dayKey(new Date()));
  const [manualMinutes, setManualMinutes] = useState("30");

  const logManual = () => {
    if (!selected) { toast.error("Select a task for the manual entry"); return; }
    const mins = parseInt(manualMinutes, 10);
    if (!Number.isFinite(mins) || mins <= 0 || mins > 600) {
      toast.error("Enter a valid duration (1–600 minutes)");
      return;
    }
    const [y, m, d] = manualDate.split("-").map(Number);
    const when = new Date(y, (m ?? 1) - 1, d ?? 1, 12, 0, 0);
    logMut.mutate({
      taskId: selected.id, taskTitle: selected.title, courseCode: selected.courseCode,
      date: when.toISOString(), minutes: mins, mode: "focus", completed: true,
    });
    toast.success(`Logged ${mins} min`, { description: `Manual entry against “${selected.title}”.` });
  };

  return (
    <div className="flex h-full flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <SectionTitle titleClassName="text-sm"
        title="Focus timer"
        description="Pomodoro sessions log against your selected task"
        actions={<Timer className={cn("h-4 w-4", runState === "running" ? "animate-pulse text-brand" : "text-muted-foreground")} />}
      />

      {/* Task selection */}
      <div className="space-y-1.5">
        <label className="text-xs font-medium text-muted-foreground" htmlFor="timer-task">Studying for</label>
        <Select value={taskId} onValueChange={setTaskId}>
          <SelectTrigger id="timer-task" className="w-full text-xs">
            <SelectValue placeholder={assignmentsQ.isLoading ? "Loading assignments…" : "Select a pending assignment"} />
          </SelectTrigger>
          <SelectContent>
            {pending.map((a) => (
              <SelectItem key={a.id} value={a.id}>
                {a.courseCode} · {a.title}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {/* Timer ring */}
      <div className="flex flex-1 flex-col items-center justify-center py-6">
        <ProgressRing
          value={runState === "idle" && secondsLeft === total ? 0 : progress}
          size={220}
          strokeWidth={14}
          color={accent}
          trackColor="#EEF2F6"
        >
          <span
            className={cn(
              "rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wide",
              mode === "focus" ? "bg-brand-soft text-brand" : "bg-success-soft text-success",
            )}
          >
            {mode === "focus" ? "Focus · 25 min" : "Break · 5 min"}
          </span>
          <span className="mt-1.5 text-4xl font-bold tabular-nums tracking-tight text-foreground">
            {String(minutes).padStart(2, "0")}:{String(seconds).padStart(2, "0")}
          </span>
          <span className="mt-0.5 text-[11px] text-muted-foreground">
            {runState === "idle" ? (secondsLeft === total ? "Ready to focus" : "Paused — resume anytime") : runState === "paused" ? "Paused" : "Stay in the zone"}
          </span>
        </ProgressRing>
      </div>

      {/* Controls */}
      <div className="flex items-center justify-center gap-2">
        {runState === "idle" ? (
          <Button className="gap-2 bg-brand text-white hover:bg-brand/90" onClick={start}>
            <Play className="h-4 w-4" /> Start focus
          </Button>
        ) : runState === "running" ? (
          <Button variant="outline" className="gap-2 bg-card" onClick={() => setRunState("paused")}>
            <Pause className="h-4 w-4" /> Pause
          </Button>
        ) : (
          <Button className="gap-2 bg-brand text-white hover:bg-brand/90" onClick={() => setRunState("running")}>
            <Play className="h-4 w-4" /> Resume
          </Button>
        )}
        {(runState === "running" || runState === "paused" || secondsLeft < total) && (
          <Button variant="outline" className="gap-2 bg-card" onClick={stop}>
            <Square className="h-3.5 w-3.5" /> Stop
          </Button>
        )}
        <Button
          variant="outline"
          className="gap-2 bg-card"
          onClick={() => {
            const next = mode === "focus" ? "break" : "focus";
            toast.info(next === "break" ? "Skipping to break" : "Back to focus");
            switchMode(next);
          }}
          aria-label="Toggle mode"
        >
          <Coffee className="h-4 w-4" /> {mode === "focus" ? "Break" : "Focus"} mode
        </Button>
      </div>

      {/* Manual time entry */}
      <div className="mt-5 rounded-lg border border-border/60 bg-muted/40 p-3">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Log time manually</p>
        <div className="mt-2 grid grid-cols-[1fr_86px_auto] items-end gap-2">
          <div className="space-y-1">
            <label className="text-[10px] text-muted-foreground" htmlFor="manual-date">Date</label>
            <Input id="manual-date" type="date" value={manualDate} onChange={(e) => setManualDate(e.target.value)} className="h-8 text-xs" />
          </div>
          <div className="space-y-1">
            <label className="text-[10px] text-muted-foreground" htmlFor="manual-mins">Minutes</label>
            <Input id="manual-mins" type="number" min={1} max={600} value={manualMinutes} onChange={(e) => setManualMinutes(e.target.value)} className="h-8 text-xs" />
          </div>
          <Button size="sm" className="h-8 gap-1 bg-brand text-[11px] text-white hover:bg-brand/90" disabled={logMut.isPending} onClick={logManual}>
            {logMut.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : null} Log
          </Button>
        </div>
      </div>
    </div>
  );
}
