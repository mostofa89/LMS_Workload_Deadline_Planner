"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Timer } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { api, errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";

// ============================================================
// Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3), Academic Advisor actor.
// An advisee's logged time compared with the estimated effort for each task over the last
// four weeks. Only available when the student allows "detail" advisor visibility; every
// view is audited on the server (GET /api/v1/app/advisees/{id}/time-tracking).
// ============================================================

export function AdviseeTimeDialog({ studentId, studentName }: { studentId: string; studentName: string }) {
  const [open, setOpen] = useState(false);
  const q = useQuery({
    queryKey: ["advisee-time", studentId],
    queryFn: () => api.getAdviseeTimeTracking(studentId),
    enabled: open,
  });
  const d = q.data;
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline" className="h-7 gap-1 bg-card px-2.5 text-[11px]" aria-label={`Time vs estimate for ${studentName}`}>
          <Timer className="h-3 w-3" /> Time vs estimate
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{studentName} — time vs estimate</DialogTitle>
          <DialogDescription>Logged study time against the estimated effort, last 4 weeks and the next 4. Shared because the student allows detailed advisor access.</DialogDescription>
        </DialogHeader>
        {q.isLoading && <Skeleton className="h-40 w-full" />}
        {q.isError && <p role="alert" className="text-xs text-danger">{errorMessage(q.error)}</p>}
        {d && (
          <div className="space-y-3">
            <dl className="grid grid-cols-3 gap-2 text-xs">
              <div className="rounded-lg bg-muted/50 p-2"><dt className="text-muted-foreground">Estimated</dt><dd className="font-semibold">{d.totalEstimatedHours} h</dd></div>
              <div className="rounded-lg bg-muted/50 p-2"><dt className="text-muted-foreground">Logged</dt><dd className="font-semibold">{d.totalLoggedHours} h</dd></div>
              <div className="rounded-lg bg-muted/50 p-2"><dt className="text-muted-foreground">Not linked to a task</dt><dd className="font-semibold">{d.otherLoggedHours} h</dd></div>
            </dl>
            {d.rows.length === 0 ? (
              <p className="text-xs text-muted-foreground">No tasks in this period.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="text-left text-muted-foreground">
                    <tr><th className="py-1.5 pr-2 font-medium">Task</th><th className="py-1.5 pr-2 font-medium">Due</th><th className="py-1.5 pr-2 text-right font-medium">Estimate</th><th className="py-1.5 pr-2 text-right font-medium">Logged</th><th className="py-1.5 text-right font-medium">Difference</th></tr>
                  </thead>
                  <tbody>
                    {d.rows.map((r) => (
                      <tr key={r.assessmentId} className="border-t border-border/60">
                        <td className="py-1.5 pr-2"><span className="font-medium text-foreground">{r.courseCode}</span> {r.title}{r.submitted && <span className="ml-1 text-success">· submitted</span>}</td>
                        <td className="py-1.5 pr-2 text-muted-foreground">{new Date(r.dueAt).toLocaleDateString()}</td>
                        <td className="py-1.5 pr-2 text-right">{r.estimatedHours} h<span className="block text-[10px] text-muted-foreground">{r.estimateSource === "student" ? "student" : "instructor"}</span></td>
                        <td className="py-1.5 pr-2 text-right">{r.loggedHours} h</td>
                        <td className={cn("py-1.5 text-right font-medium", r.varianceHours > 0 ? "text-warning" : "text-muted-foreground")}>{r.varianceHours > 0 ? "+" : ""}{r.varianceHours} h</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
