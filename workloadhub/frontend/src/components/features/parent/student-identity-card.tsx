"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { StatusBadge } from "@/components/common/badges";
import { Eye } from "lucide-react";
import type { ParentSummary } from "./parent-shared";

// ============================================================
// Family Portal — linked student identity card (read-only)
// ============================================================

export function StudentIdentityCard({ student }: { student: ParentSummary["student"] }) {
  return (
    <div className="flex flex-wrap items-center gap-4 rounded-xl border border-border/70 bg-card p-4 shadow-card">
      <Avatar className="h-12 w-12 border border-border/70">
        <AvatarFallback className="bg-brand-soft text-sm font-semibold text-brand">
          {student.avatarInitials}
        </AvatarFallback>
      </Avatar>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold text-foreground">{student.name}</h2>
          <span className="rounded-md bg-muted px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">
            {student.studentId}
          </span>
        </div>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {student.program} · {student.year}
        </p>
      </div>
      <div className="flex items-center gap-2">
        <StatusBadge tone="brand">{student.semester}</StatusBadge>
        <StatusBadge tone="neutral">
          <Eye className="h-3 w-3" />
          View-only access
        </StatusBadge>
      </div>
    </div>
  );
}
