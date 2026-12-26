"use client";

// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CalendarDays, Send, TriangleAlert } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/common/badges";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useAuth } from "@/contexts/auth-context";
import { api, errorMessage } from "@/lib/api";
import { PageTransition } from "@/components/common/page-transition";

// Examinations — the registrar's exam scheduling console. The ML
// conflict-risk column comes from the registrar-specific model.
export default function ExaminationsPage() {
  const registrar = useAuth().user?.role === "registrar";
  const qc = useQueryClient();
  const examsQ = useQuery({ queryKey: ["exams"], queryFn: () => api.getExams() });
  const mlQ = useQuery({ enabled: registrar, queryKey: ["ml-predictions", "registrar"], queryFn: () => api.getRolePredictions("registrar"), staleTime: 60_000 });

  const publishM = useMutation({
    mutationFn: () => api.publishExamSchedule(),
    onSuccess: () => { toast.success("Exam schedule published", { description: "Students and faculty can now see their exam timetable." }); qc.invalidateQueries({ queryKey: ["exams"] }); },
    onError: (e) => toast.error("Publish failed", { description: errorMessage(e) }),
  });

  const exams = examsQ.data ?? [];
  const risks: Record<string, number> = {};
  for (const s of (mlQ.data?.predictions as any)?.slotRisks ?? []) risks[s.examId] = s.conflictRisk;
  const drafts = exams.filter((e) => e.status !== "published").length;

  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Examinations"
        subtitle={registrar ? "Exam timetable, seating and ML conflict screening before publication" : "Exam timetable and seating"}
        actions={registrar &&
          <Button size="sm" className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90" onClick={() => publishM.mutate()} disabled={publishM.isPending || drafts === 0}>
            <Send className="h-3.5 w-3.5" /> Publish schedule {drafts > 0 ? `(${drafts} pending)` : ""}
          </Button>
        }
      />

      <div className="grid gap-3 sm:grid-cols-3">
        <Card className="shadow-card"><CardContent className="p-4">
          <p className="text-[10px] uppercase text-muted-foreground">Scheduled exams</p>
          <p className="text-xl font-bold text-foreground">{exams.length}</p>
        </CardContent></Card>
        <Card className="shadow-card"><CardContent className="p-4">
          <p className="text-[10px] uppercase text-muted-foreground">High conflict risk</p>
          <p className="text-xl font-bold text-danger">{mlQ.data ? Object.values(risks).filter((r) => r >= 0.5).length : "—"}</p>
        </CardContent></Card>
        <Card className="shadow-card"><CardContent className="p-4">
          <p className="text-[10px] uppercase text-muted-foreground">Total seating demand</p>
          <p className="text-xl font-bold text-foreground">{exams.reduce((a, e) => a + (e.enrolled ?? 0), 0)}</p>
        </CardContent></Card>
      </div>

      <Card className="shadow-card">
        <CardContent className="p-0">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/50/80">
                <TableHead className="text-xs">Course</TableHead>
                <TableHead className="text-xs">Date & time</TableHead>
                <TableHead className="text-xs">Room</TableHead>
                <TableHead className="text-xs">Seats / enrolled</TableHead>
                <TableHead className="text-xs">Invigilators</TableHead>
                <TableHead className="text-xs">ML conflict risk</TableHead>
                <TableHead className="text-xs">Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {exams.map((e) => {
                const risk = risks[e.id] ?? 0;
                return (
                  <TableRow key={e.id}>
                    <TableCell>
                      <p className="text-xs font-semibold text-foreground">{e.courseCode}</p>
                      <p className="text-[10px] text-muted-foreground">{e.courseName}</p>
                    </TableCell>
                    <TableCell className="text-xs">
                      <span className="flex items-center gap-1.5"><CalendarDays className="h-3 w-3 text-muted-foreground" />
                        {new Date(e.date).toLocaleDateString(undefined, { month: "short", day: "numeric" })} · {e.startTime} · {e.durationMinutes}min
                      </span>
                    </TableCell>
                    <TableCell className="text-xs">{e.room}</TableCell>
                    <TableCell className="text-xs">{e.seats} / {e.enrolled}</TableCell>
                    <TableCell className="max-w-40 truncate text-[11px] text-muted-foreground">{e.invigilators?.join(", ")}</TableCell>
                    <TableCell>
                      {risks[e.id] === undefined ? "—" : <span className={`flex w-fit items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-semibold ${risk >= 0.5 ? "bg-danger-soft text-danger" : risk >= 0.25 ? "bg-warning-soft text-warning" : "bg-success-soft text-success"}`}>
                        {risk >= 0.5 && <TriangleAlert className="h-3 w-3" />}{Math.round(risk * 100)}%
                      </span>}
                    </TableCell>
                    <TableCell>
                      <StatusBadge
                        tone={e.status === "published" ? "success" : e.status === "clash" ? "danger" : e.status === "scheduled" ? "info" : "neutral"}
                      >
                        {e.status}
                      </StatusBadge>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </PageTransition>
  );
}
