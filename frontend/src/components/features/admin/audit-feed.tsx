"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { StatusBadge, ROLE_TONES } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { ScrollText, ShieldCheck, FileClock, Send, KeyRound, Zap } from "lucide-react";
import { timeAgo } from "@/components/features/instructor/instructor-shared";
import type { AuditLog } from "@/types";

// ============================================================
// Admin — recent activity feed from the audit log (top 6)
// ============================================================

function actionIcon(action: string) {
  if (action.includes("PERMISSION") || action.includes("LOGIN")) return ShieldCheck;
  if (action.includes("PUBLISHED") || action.includes("SWAP")) return Send;
  if (action.includes("EXTENDED") || action.includes("COUNTER") || action.includes("REJECTED")) return FileClock;
  if (action.includes("THRESHOLD")) return Zap;
  return ScrollText;
}

export function AuditFeed() {
  const logsQ = useQuery({ queryKey: ["audit-logs"], queryFn: () => api.getAuditLogs() });

  if (logsQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-12 w-full" />)}
      </div>
    );
  }

  const logs = (logsQ.data ?? []).slice(0, 6);

  return (
    <ul className="space-y-2.5">
      {logs.map((log: AuditLog) => {
        const Icon = actionIcon(log.action);
        return (
          <li key={log.id} className="flex items-center gap-3 rounded-lg border border-border/60 p-2.5 transition-colors hover:bg-brand-soft/20">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted">
              <Icon className="h-3.5 w-3.5 text-muted-foreground" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate font-mono text-[11px] font-semibold text-foreground">{log.action}</p>
              <p className="truncate text-[11px] text-muted-foreground">
                {log.user} · {log.resource}
              </p>
            </div>
            <StatusBadge tone={ROLE_TONES[log.role]} dot={false} className="hidden sm:inline-flex">{log.role}</StatusBadge>
            <StatusBadge tone={log.status === "success" ? "success" : log.status === "failed" ? "danger" : "warning"}>
              {log.status}
            </StatusBadge>
            <span className="w-14 shrink-0 text-right text-[10px] text-muted-foreground">{timeAgo(log.timestamp)}</span>
          </li>
        );
      })}
    </ul>
  );
}
