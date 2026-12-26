"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useQuery } from "@tanstack/react-query";
import { HeartPulse } from "lucide-react";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";

// ============================================================
// Admin — live service checks: API liveness, background jobs, open tickets.
// ============================================================

export function SystemHealthCards() {
  const ready = useQuery({ queryKey: ["ready"], queryFn: api.getReadiness, refetchInterval: 30_000, retry: 0 });
  const ov = useQuery({ queryKey: ["admin-overview"], queryFn: api.getAdminOverview, staleTime: 60_000 });
  const lastJob = (ov.data?.jobs ?? []).map((j) => j.lastFinishedAt).filter(Boolean).sort().at(-1) ?? null;
  const cards = [
    {
      label: "API",
      value: ready.data?.status ?? (ready.isError ? "unreachable" : "…"),
      detail: "Backend health",
      ok: ready.data?.status === "ok",
    },
    {
      label: "Background jobs",
      value: lastJob ? new Date(lastJob).toLocaleTimeString() : "No runs yet",
      detail: `${ov.data?.activeNow ?? 0} users active now · ${ov.data?.openTickets ?? 0} open tickets`,
      ok: !!lastJob,
    },
  ];
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {cards.map((h) => (
        <div key={h.label} className="rounded-lg border border-border/70 bg-card p-3.5 shadow-card">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-medium text-muted-foreground">{h.label}</p>
            <HeartPulse className="h-3.5 w-3.5 text-muted-foreground" />
          </div>
          <p className="mt-1 text-xl font-semibold tracking-tight text-foreground">{h.value}</p>
          <div className="mt-2 flex items-center justify-between gap-2">
            <p className="truncate text-[10px] text-muted-foreground">{h.detail}</p>
            <StatusBadge tone={h.ok ? "success" : "warning"}>{h.ok ? "Healthy" : "Check"}</StatusBadge>
          </div>
        </div>
      ))}
    </div>
  );
}
