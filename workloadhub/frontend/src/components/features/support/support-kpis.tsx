"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { Inbox, Clock3, CheckCircle2, ArrowUpRight, Timer } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import type { SupportTicket } from "@/types";

// ============================================================
// Support — helpdesk KPI row
// ============================================================

export function SupportKpis({ tickets }: { tickets: SupportTicket[] }) {
  const open = tickets.filter((t) => t.status === "open").length;
  const pending = tickets.filter((t) => t.status === "pending").length;
  const resolved = tickets.filter((t) => t.status === "resolved").length;
  const escalated = tickets.filter((t) => t.status === "escalated").length;
  // Median minutes from a ticket being opened to the first reply from support.
  const waits = tickets
    .map((t) => {
      const first = t.conversation.find((c) => c.role === "support");
      return first ? (new Date(first.at).getTime() - new Date(t.createdAt).getTime()) / 60000 : null;
    })
    .filter((m): m is number => m !== null && m >= 0)
    .sort((a, b) => a - b);
  const median = waits.length ? waits[Math.floor(waits.length / 2)] : null;
  const firstResponse = median === null ? "—" : median < 60 ? `${Math.round(median)}m` : `${(median / 60).toFixed(1)}h`;

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
      <StatCard
        label="Open tickets"
        value={open}
        icon={Inbox}
        iconClassName={open ? "bg-danger-soft text-danger" : "bg-success-soft text-success"}
      />
      <StatCard label="Pending" value={pending} icon={Clock3} iconClassName="bg-warning-soft text-warning" />
      <StatCard label="Resolved" value={resolved} icon={CheckCircle2} iconClassName="bg-success-soft text-success" />
      <StatCard label="Escalated" value={escalated} icon={ArrowUpRight} iconClassName="bg-purple-soft text-purple" />
      <StatCard
        label="Median first response"
        value={firstResponse}
        icon={Timer}
        iconClassName="bg-brand-soft text-brand"
        footer={<p className="text-[11px] text-muted-foreground">{waits.length} answered tickets</p>}
      />
    </div>
  );
}
