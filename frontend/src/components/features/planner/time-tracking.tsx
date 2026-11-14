"use client";

// Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { CalendarCheck, Flame, History, TimerReset } from "lucide-react";
import { GroupedBarChart } from "@/components/charts/charts";
import { ChartCard } from "@/components/charts/chart-card";
import { ChartSkeleton, TableSkeleton } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { SectionTitle } from "@/components/common/page-header";
import { api } from "@/lib/api";
import { courseColor, dayKey, fmtHour, timeAgo, daysOfThisWeek } from "./planner-utils";
import { PomodoroTimer } from "./pomodoro-timer";

export function TimeTracking() {
  const sessionsQ = useQuery({ queryKey: ["timer-sessions"], queryFn: () => api.getTimerSessions() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses });
  const courses = coursesQ.data ?? [];

  const sessions = sessionsQ.data ?? [];
  const todayKey = dayKey(new Date());

  const todaySessions = useMemo(
    () =>
      sessions
        .filter((s) => dayKey(s.date) === todayKey)
        .sort((a, b) => new Date(b.date).getTime() - new Date(a.date).getTime()),
    [sessions, todayKey],
  );

  // ── Weekly summary ──
  const week = useMemo(() => {
    const days = daysOfThisWeek();

    const chartData = days.map((d) => {
      const key = dayKey(d);
      const daySessions = sessions.filter((s) => dayKey(s.date) === key);
      return {
        day: d.toLocaleDateString("en-US", { weekday: "short" }),
        focus: daySessions.filter((s) => s.mode === "focus").reduce((sum, s) => sum + s.minutes, 0),
        break: daySessions.filter((s) => s.mode === "break").reduce((sum, s) => sum + s.minutes, 0),
      };
    });

    const weekSessions = sessions.filter((s) => days.some((d) => dayKey(d) === dayKey(s.date)));
    const focusMinutes = weekSessions.filter((s) => s.mode === "focus").reduce((sum, s) => sum + s.minutes, 0);
    const avgLength = weekSessions.length > 0 ? Math.round(focusMinutes / Math.max(1, weekSessions.filter((s) => s.mode === "focus").length)) : 0;

    // Streak: consecutive days with at least one session, ending today (or yesterday if today is empty)
    const withSession = new Set(sessions.map((s) => dayKey(s.date)));
    let streak = 0;
    const cursor = new Date();
    if (!withSession.has(dayKey(cursor))) cursor.setDate(cursor.getDate() - 1);
    for (let i = 0; i < 30; i++) {
      if (withSession.has(dayKey(cursor))) {
        streak += 1;
        cursor.setDate(cursor.getDate() - 1);
      } else break;
    }

    return { chartData, focusHours: Math.round((focusMinutes / 60) * 10) / 10, avgLength, streak };
  }, [sessions]);

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-5">
      {/* ── Pomodoro ── */}
      <div className="lg:col-span-2">
        <PomodoroTimer />
      </div>

      {/* ── Weekly summary + history ── */}
      <div className="space-y-4 lg:col-span-3">
        {sessionsQ.isLoading ? (
          <ChartSkeleton />
        ) : (
          <ChartCard
            title="Weekly focus summary"
            description="Focus vs break minutes per day · current week"
            actions={
              <span className="inline-flex items-center gap-1 rounded-full bg-warning-soft px-2 py-0.5 text-[11px] font-semibold text-warning">
                <Flame className="h-3 w-3" /> {week.streak}-day streak
              </span>
            }
          >
            <div className="mb-3 grid grid-cols-3 gap-2">
              <div className="rounded-lg bg-muted/60 px-3 py-2">
                <p className="flex items-center gap-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
                  <TimerReset className="h-3 w-3" /> Focus this week
                </p>
                <p className="mt-0.5 text-sm font-semibold text-foreground">{fmtHour(week.focusHours)}</p>
              </div>
              <div className="rounded-lg bg-muted/60 px-3 py-2">
                <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">Streak days</p>
                <p className="mt-0.5 text-sm font-semibold text-foreground">{week.streak} day{week.streak === 1 ? "" : "s"}</p>
              </div>
              <div className="rounded-lg bg-muted/60 px-3 py-2">
                <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">Avg session</p>
                <p className="mt-0.5 text-sm font-semibold text-foreground">{week.avgLength} min</p>
              </div>
            </div>
            <GroupedBarChart
              data={week.chartData}
              xKey="day"
              height={200}
              series={[
                { key: "focus", color: "#1A56DB", label: "Focus (min)" },
                { key: "break", color: "#10B981", label: "Break (min)" },
              ]}
              valueFormatter={(v) => `${v} min`}
            />
          </ChartCard>
        )}

        {/* Today's sessions */}
        <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
          <SectionTitle titleClassName="text-sm"
            title="Today's sessions"
            description={`${todaySessions.length} session${todaySessions.length === 1 ? "" : "s"} logged today`}
            actions={<History className="h-4 w-4 text-muted-foreground" />}
          />
          {sessionsQ.isLoading ? (
            <TableSkeleton rows={3} className="border-0 shadow-none" />
          ) : todaySessions.length === 0 ? (
            <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-border bg-muted/30 px-6 py-8 text-center">
              <CalendarCheck className="h-6 w-6 text-muted-foreground" />
              <p className="mt-2 text-sm font-semibold text-foreground">No sessions yet today</p>
              <p className="mt-1 text-xs text-muted-foreground">Start the focus timer or log time manually to see it here.</p>
            </div>
          ) : (
            <ul className="max-h-72 space-y-2 overflow-y-auto scroll-slim pr-0.5">
              {todaySessions.map((s) => (
                <li
                  key={s.id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-border/60 bg-background px-3 py-2"
                >
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-foreground">{s.taskTitle}</p>
                    <div className="mt-0.5 flex items-center gap-1.5">
                      <span
                        className="rounded-md px-1.5 py-px text-[10px] font-semibold text-white"
                        style={{ background: courseColor(s.courseCode, courses) }}
                      >
                        {s.courseCode}
                      </span>
                      <span className="text-[10px] text-muted-foreground">{timeAgo(s.date)}</span>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <StatusBadge tone={s.mode === "focus" ? "brand" : "success"}>{s.mode === "focus" ? "Focus" : "Break"}</StatusBadge>
                    <span className="text-xs font-semibold tabular-nums text-foreground">{s.minutes} min</span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
