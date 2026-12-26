"use client";

// Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { BrainCircuit, ChartColumn, Gauge, TrendingUp, TriangleAlert } from "lucide-react";
import { api } from "@/lib/api";
import type { Role } from "@/types";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { AreaTrendChart, DonutChart, GroupedBarChart, MultiLineChart } from "@/components/charts/charts";
import { cn } from "@/lib/utils";
import { useAuth } from "@/contexts/auth-context";
import { AskModelButton } from "./model-chat";

// ============================================================
// Role-specific ML predictions card.
// Each role has its OWN trained model served by FastAPI
// (GET /api/ml/{role}). This component visualises the live
// prediction bundle — including the model's statistical graph
// series (bar / line / area / pie) — on the signed-in dashboard.
// ============================================================

const bandTone: Record<string, string> = {
  low: "bg-success-soft text-success",
  medium: "bg-warning-soft text-warning",
  high: "bg-danger-soft text-danger",
  critical: "bg-danger text-white",
  moderate: "bg-warning-soft text-warning",
};

function Band({ band }: { band: string }) {
  return (
    <span className={cn("rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide", bandTone[band] ?? "bg-muted text-muted-foreground")}>
      {band}
    </span>
  );
}

function Bar({ value, tone = "bg-brand" }: { value: number; tone?: string }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
      <div className={cn("h-full rounded-full", tone)} style={{ width: `${Math.min(100, Math.max(3, value * 100))}%` }} />
    </div>
  );
}

const SERIES_COLORS = ["#8B5CF6", "#1A56DB", "#2563EB", "#F59E0B", "#EF4444", "#10B981"];
const BAND_COLORS: Record<string, string> = {
  low: "#10B981", medium: "#F59E0B", high: "#EF4444", critical: "#B91C1C", moderate: "#F59E0B",
};

interface StatChart {
  id: string;
  title: string;
  type: "bar" | "line" | "area" | "pie" | "radial";
  xKey?: string;
  yKey?: string;
  nameKey?: string;
  dataKey?: string;
  data: Record<string, unknown>[];
}

/** Renders the model's chart-ready series (served by /api/ml/{role}). */
function StatCharts({ charts }: { charts: StatChart[] }) {
  if (!charts?.length) return null;
  return (
    <div className="space-y-3 border-t border-border/60 pt-3">
      <p className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
        <ChartColumn className="h-3.5 w-3.5 text-purple" /> Statistical analysis
      </p>
      <div className={cn("grid gap-4", charts.length > 1 ? "lg:grid-cols-2" : "grid-cols-1")}>
        {charts.slice(0, 2).map((chart) => (
          <div key={chart.id} className="rounded-lg bg-muted/50/70 p-2.5">
            <p className="mb-1 px-1 text-[11px] font-medium text-foreground/70">{chart.title}</p>
            <StatChartRenderer chart={chart} />
          </div>
        ))}
      </div>
    </div>
  );
}

function StatChartRenderer({ chart }: { chart: StatChart }) {
  const { type, data } = chart;
  if (type === "pie") {
    const nameKey = chart.nameKey ?? "band";
    const dataKey = chart.dataKey ?? "count";
    return (
      <DonutChart
        height={150}
        innerRadius={44}
        outerRadius={62}
        data={data.map((d) => ({
          name: String(d[nameKey] ?? "—"),
          value: Number(d[dataKey] ?? 0),
          color: BAND_COLORS[String(d[nameKey] ?? "").toLowerCase()] ?? SERIES_COLORS[0],
        }))}
      />
    );
  }
  if (type === "radial") {
    return (
      <GroupedBarChart
        height={150}
        layout="vertical"
        data={data}
        xKey={chart.xKey ?? "driver"}
        series={[{ key: "value", color: SERIES_COLORS[0], label: "Level" }]}
        valueFormatter={(v) => `${Math.round(v)}%`}
      />
    );
  }
  // derive up to two numeric series from the payload
  const xKey = chart.xKey ?? "date";
  const numericKeys = Object.keys(data[0] ?? {}).filter(
    (k) => k !== xKey && data.every((row) => typeof row[k] === "number"),
  );
  const keys = numericKeys.slice(0, 2);
  const series = keys.map((k, i) => ({
    key: k,
    color: SERIES_COLORS[i % SERIES_COLORS.length],
    label: k.replace(/([A-Z])/g, " $1").replace(/^./, (c) => c.toUpperCase()),
  }));
  if (!series.length) return null;
  if (type === "line") return <MultiLineChart height={150} data={data} xKey={xKey} series={series} />;
  if (type === "area") return <AreaTrendChart height={150} data={data} xKey={xKey} series={series} />;
  return <GroupedBarChart height={150} data={data} xKey={xKey} series={series} />;
}

export function RolePredictions({ role }: { role?: Role }) {
  // The backend only serves a role's OWN model to that role's JWT
  // (any other target needs ml.access). Pages like /support are
  // reachable by every role via the header help link, so the
  // signed-in identity always wins over the page's default prop —
  // otherwise e.g. an admin visiting /support would fire
  // GET /ml/support and get a 403.
  const { user } = useAuth();
  const activeRole = (user?.role ?? role ?? "student") as Role;

  const hasModel = activeRole !== "exam_controller"; // the one role without a prediction card

  const q = useQuery({
    queryKey: ["ml-predictions", activeRole],
    queryFn: () => api.getRolePredictions(activeRole),
    enabled: hasModel,
    staleTime: 60_000,
    retry: 1,
    refetchInterval: 120_000,
  });

  if (!hasModel) return null;
  if (q.isLoading) {
    return (
      <Card className="shadow-card">
        <CardHeader className="pb-2"><Skeleton className="h-4 w-52" /></CardHeader>
        <CardContent className="space-y-3">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-10 w-full" />
        </CardContent>
      </Card>
    );
  }

  const data = q.data;
  if (!data?.predictions) {
    return null; // backend offline — dashboards stay clean
  }

  const p = data.predictions as Record<string, any> & { summary?: string };
  const metrics = Object.entries(data.model.metrics ?? {}).map(
    ([k, v]) => `${k === "roc_auc" ? "ROC AUC" : k.replace(/_/g, " ")} ${typeof v === "number" ? v.toFixed(3) : String(v)}`,
  );

  return (
    <Card className="overflow-hidden border-l-4 border-l-purple shadow-card">
      <CardHeader className="flex-row items-start justify-between space-y-0 pb-3">
        <div>
          <CardTitle className="flex items-center gap-2 text-sm text-foreground">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-purple-soft">
              <BrainCircuit className="h-4 w-4 text-purple" />
            </span>
            ML Prediction — {data.model.name}
          </CardTitle>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {data.model.algorithm} · live inference at {new Date(data.generatedAt).toLocaleTimeString()}
          </p>
        </div>
        <div className="hidden flex-wrap justify-end gap-1 sm:flex">
          {metrics.slice(0, 3).map((m) => (
            <span key={m} className="rounded-md bg-purple-soft px-1.5 py-0.5 text-[10px] font-medium text-purple">{m}</span>
          ))}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <PredictionsByRole role={activeRole} p={p} />
        <StatCharts charts={(p.charts ?? []) as StatChart[]} />
        {p.summary && (
          <p className="flex items-start gap-2 rounded-lg bg-muted/50 px-3 py-2 text-xs leading-relaxed text-foreground/70">
            <TrendingUp className="mt-0.5 h-3.5 w-3.5 shrink-0 text-purple" /> {p.summary}
          </p>
        )}
        <AskModelButton />
      </CardContent>
    </Card>
  );
}

function PredictionsByRole({ role, p }: { role: Role; p: Record<string, any> & { summary?: string } }) {
  const X = p as Record<string, any>;

  if (role === "student") {
    return (
      <>
        <div className="flex items-center gap-4">
          <div className="flex h-16 w-16 flex-col items-center justify-center rounded-xl bg-purple-soft">
            <span className="text-lg font-bold text-purple">{Math.round((X.overallMissRisk ?? 0) * 100)}%</span>
            <span className="text-[9px] uppercase text-purple/70">miss risk</span>
          </div>
          <div className="flex-1 space-y-1">
            <div className="flex items-center gap-2 text-xs font-medium text-foreground">
              Next-deadline risk <Band band={X.riskBand ?? "low"} />
            </div>
            <p className="text-[11px] text-muted-foreground">Recommended focus: {X.recommendedDailyHours ?? "—"}h / day</p>
          </div>
        </div>
        <div className="space-y-2">
          {(X.assignmentsAtRisk ?? []).slice(0, 4).map((a: any) => (
            <div key={a.assignmentId} className="space-y-1">
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="truncate font-medium text-foreground/80">{a.title}</span>
                <span className="flex shrink-0 items-center gap-1.5">
                  <span className="text-[10px] text-muted-foreground">{a.courseCode}</span>
                  <span className={cn("font-semibold", a.missRisk >= 0.5 ? "text-danger" : "text-foreground/70")}>{Math.round(a.missRisk * 100)}%</span>
                </span>
              </div>
              <Bar value={a.missRisk} tone={a.missRisk >= 0.5 ? "bg-danger" : a.missRisk >= 0.25 ? "bg-warning" : "bg-success"} />
            </div>
          ))}
        </div>
      </>
    );
  }

  if (role === "instructor" || role === "teaching_assistant") {
    return (
      <>
        <div className="grid grid-cols-2 gap-3">
          <div className="rounded-lg bg-muted/50 p-3">
            <p className="text-[10px] uppercase text-muted-foreground">Grading backlog</p>
            <p className="text-lg font-bold text-foreground">{X.totalGradingHours ?? 0}h</p>
          </div>
          <div className="rounded-lg bg-muted/50 p-3">
            <p className="text-[10px] uppercase text-muted-foreground">Flagged students</p>
            <p className="text-lg font-bold text-foreground">{(X.atRiskStudents ?? []).length}</p>
          </div>
        </div>
        <div className="space-y-2">
          {(X.gradingQueue ?? []).slice(0, 3).map((g: any) => (
            <div key={g.submissionId} className="flex items-center justify-between gap-2 text-xs">
              <span className="truncate text-foreground/80">{g.studentName} — <span className="text-muted-foreground">{g.assignmentTitle}</span></span>
              <span className="shrink-0 rounded-md bg-muted px-1.5 py-0.5 font-medium text-foreground/70">~{g.predictedMinutes} min</span>
            </div>
          ))}
        </div>
      </>
    );
  }

  if (role === "coordinator") {
    return (
      <>
        <div className="flex items-center gap-2 text-xs font-medium text-foreground">
          <TriangleAlert className="h-3.5 w-3.5 text-warning" />
          {(X.highRiskDays ?? []).length} high-clash-risk days in the next 14
        </div>
        <div className="grid grid-cols-7 gap-1">
          {(X.clashForecast ?? []).slice(0, 14).map((d: any) => (
            <div key={d.date} className={cn("rounded-md px-1 py-1.5 text-center", d.band === "critical" ? "bg-danger text-white" : d.band === "high" ? "bg-danger-soft" : d.band === "medium" ? "bg-warning-soft" : "bg-success-soft")}>
              <p className="text-[9px] font-medium opacity-80">{new Date(d.date).toLocaleDateString(undefined, { weekday: "narrow" })}</p>
              <p className="text-[10px] font-bold">{Math.round(d.clashProbability * 100)}%</p>
            </div>
          ))}
        </div>
      </>
    );
  }

  if (role === "department_head") {
    return (
      <div className="space-y-2">
        {(X.courseForecasts ?? []).slice(0, 4).map((c: any) => (
          <div key={c.courseCode} className="space-y-1">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-foreground/80">{c.courseCode} · {c.courseName}</span>
              <span className="text-[10px] text-muted-foreground">{c.predictedCompletion}% completion · {Math.round(c.predictedAtRiskShare * 100)}% at risk</span>
            </div>
            <Bar value={c.predictedAtRiskShare * 2} tone={c.predictedAtRiskShare > 0.2 ? "bg-danger" : "bg-brand"} />
          </div>
        ))}
      </div>
    );
  }

  if (role === "advisor") {
    return (
      <div className="space-y-2">
        {(X.interventionList ?? []).slice(0, 4).map((s: any) => (
          <div key={s.name ?? s.id} className="flex items-center justify-between gap-2 text-xs">
            <span className="truncate font-medium text-foreground/80">{s.name}</span>
            <span className="flex shrink-0 items-center gap-2">
              <span className="text-[10px] text-muted-foreground">success {Math.round((s.successProbability ?? 0) * 100)}%</span>
              <Band band={s.priorityScore >= 0.5 ? "high" : s.priorityScore >= 0.25 ? "medium" : "low"} />
            </span>
          </div>
        ))}
      </div>
    );
  }

  if (role === "parent") {
    const idx = X.stressIndex ?? 0;
    return (
      <div className="flex items-center gap-4">
        <div className="flex h-16 w-16 flex-col items-center justify-center rounded-xl bg-purple-soft">
          <Gauge className="h-4 w-4 text-purple" />
          <span className="text-lg font-bold text-purple">{Math.round(idx)}</span>
          <span className="text-[9px] uppercase text-purple/70">/ 100</span>
        </div>
        <div className="flex-1 space-y-1.5">
          <div className="flex items-center gap-2 text-xs font-medium text-foreground">Workload stress <Band band={X.band ?? "low"} /></div>
          <Bar value={idx / 100} tone={idx >= 66 ? "bg-danger" : idx >= 40 ? "bg-warning" : "bg-success"} />
          <p className="text-[11px] text-muted-foreground">
            {X.drivers?.weeklyLoad}h planned this week · {X.drivers?.overdue} overdue · {X.drivers?.upcomingExams} exams ahead
          </p>
        </div>
      </div>
    );
  }

  if (role === "registrar") {
    return (
      <div className="space-y-2">
        {(X.slotRisks ?? []).slice(0, 4).map((s: any) => (
          <div key={s.examId} className="flex items-center justify-between gap-2 text-xs">
            <span className="truncate text-foreground/80">
              <span className="font-medium">{s.courseCode}</span> · {new Date(s.date).toLocaleDateString()} {s.startTime}
              <span className="ml-1.5 text-[10px] text-muted-foreground">({s.sameDayExams} same-day)</span>
            </span>
            <span className={cn("shrink-0 font-semibold", s.conflictRisk >= 0.5 ? "text-danger" : "text-foreground/70")}>{Math.round(s.conflictRisk * 100)}%</span>
          </div>
        ))}
      </div>
    );
  }

  if (role === "admin") {
    return (
      <>
        <div className="flex items-center gap-4">
          <div className="rounded-lg bg-muted/50 px-3 py-2">
            <p className="text-[10px] uppercase text-muted-foreground">Tickets next 7 days</p>
            <p className="text-lg font-bold text-foreground">{X.weeklyTotal ?? 0}</p>
          </div>
          <div className={cn("rounded-lg px-3 py-2", X.anomaly ? "bg-danger-soft" : "bg-success-soft")}>
            <p className="text-[10px] uppercase text-muted-foreground">Today&apos;s residual</p>
            <p className={cn("text-lg font-bold", X.anomaly ? "text-danger" : "text-success")}>{X.anomalyZScore > 0 ? "+" : ""}{X.anomalyZScore}σ</p>
          </div>
        </div>
        <div className="flex items-end gap-1">
          {(X.ticketForecast ?? []).map((f: any) => (
            <div key={f.date} className="flex flex-1 flex-col items-center gap-1">
              <div className="w-full rounded-t bg-purple/70" style={{ height: `${Math.max(8, (f.predictedTickets / 30) * 40)}px` }} />
              <span className="text-[9px] text-muted-foreground">{new Date(f.date).toLocaleDateString(undefined, { weekday: "narrow" })}</span>
            </div>
          ))}
        </div>
      </>
    );
  }

  if (role === "support") {
    return (
      <div className="space-y-2">
        {(X.triage ?? []).slice(0, 4).map((t: any) => (
          <div key={t.ticketId} className="flex items-center justify-between gap-2 text-xs">
            <span className="truncate text-foreground/80">{t.subject}</span>
            <span className="flex shrink-0 items-center gap-2">
              <span className="text-[10px] text-muted-foreground">~{t.predictedResolutionHours}h</span>
              <Band band={t.escalationProbability >= 0.6 ? "high" : t.escalationProbability >= 0.4 ? "medium" : "low"} />
            </span>
          </div>
        ))}
      </div>
    );
  }

  return null;
}
