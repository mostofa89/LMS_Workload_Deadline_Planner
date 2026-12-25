"use client";

// Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CheckCircle2, ShieldAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage } from "@/lib/api";

// ============================================================
// Escalation alerts (F18): missed or repeatedly missed work and at-risk indicators, sent only to the
// staff the rules address (advisor, instructors). Each shows its reasons. Acknowledging records that
// someone has looked at it (audited); it never changes grades, eligibility or access.
// ============================================================

const RULE_LABEL: Record<string, string> = { missed: "Missed work", repeated_missed: "Repeated missed deadlines", at_risk: "Early-warning level" };

export function EscalationAlerts() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["escalation-alerts"], queryFn: api.getAlerts });
  const ack = useMutation({
    mutationFn: (id: string) => api.acknowledgeAlert(id),
    onSuccess: (a) => {
      qc.setQueryData<typeof q.data>(["escalation-alerts"], (old) => old?.map((x) => (x.id === a.id ? a : x)));
      toast.success("Alert acknowledged", { description: a.student_name });
    },
    onError: (e) => toast.error("Couldn't acknowledge", { description: errorMessage(e) }),
  });
  if (q.isLoading) return <Skeleton className="h-24 w-full" />;
  if (q.isError) return <p role="alert" className="text-xs text-danger">{errorMessage(q.error)}</p>;
  const rows = q.data ?? [];
  if (rows.length === 0) return null; // nothing addressed to you
  const open = rows.filter((r) => r.status === "open").length;
  return (
    <section aria-labelledby="esc-h" className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="esc-h" className="flex items-center gap-2 text-sm font-semibold text-foreground"><ShieldAlert className="h-4 w-4 text-danger" /> Escalation alerts</h2>
        <span className="text-[11px] text-muted-foreground">{open} open · for human review only</span>
      </div>
      <ul className="mt-3 max-h-96 space-y-2 overflow-y-auto scroll-slim">
        {rows.map((a) => (
          <li key={a.id} className="rounded-lg border border-border/60 p-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-sm font-medium text-foreground">{a.student_name || "Student"}</p>
                <p className="text-[11px] text-muted-foreground">{RULE_LABEL[a.rule_key] ?? a.rule_key} · {new Date(a.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</p>
              </div>
              <div className="flex items-center gap-1.5">
                <Badge className={a.level === "high" ? "bg-danger-soft text-danger" : "bg-warning-soft text-warning"}>{a.level}</Badge>
                {a.status === "open" ? (
                  <Button size="sm" variant="outline" className="h-7 text-[11px]" disabled={ack.isPending} onClick={() => ack.mutate(a.id)}>Acknowledge</Button>
                ) : (
                  <span className="flex items-center gap-1 text-[11px] text-success"><CheckCircle2 className="h-3 w-3" /> Acknowledged</span>
                )}
              </div>
            </div>
            {a.reasons.length > 0 && (
              <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-xs text-foreground">
                {a.reasons.map((r, i) => <li key={i}>{String(r.text ?? r.code ?? "")}</li>)}
              </ul>
            )}
            <p className="mt-1 text-[10px] text-muted-foreground">{a.why}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
