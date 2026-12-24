"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import type { ColumnDef } from "@tanstack/react-table";
import type { AuditLog, Role } from "@/types";
import { ROLE_TONES, StatusBadge } from "@/components/common/badges";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { fmtDateTime } from "@/components/features/instructor/instructor-shared";

// ============================================================
// Shared pieces of the admin audit log and the support audit viewer
// ============================================================

export const AUDIT_STATUS_TONES = { success: "success", failed: "danger", warning: "warning" } as const;

/** Every audit column except "Details", which each screen renders its own way. */
export const AUDIT_COLUMNS: ColumnDef<AuditLog, unknown>[] = [
  {
    accessorKey: "timestamp",
    header: "Timestamp",
    cell: ({ row }) => <span className="whitespace-nowrap text-[11px] text-muted-foreground">{fmtDateTime(row.original.timestamp)}</span>,
  },
  { accessorKey: "user", header: "User", cell: ({ row }) => <span className="font-mono text-[11px] text-foreground">{row.original.user}</span> },
  {
    accessorKey: "role",
    header: "Role",
    cell: ({ row }) => <StatusBadge tone={ROLE_TONES[row.original.role as Role]}>{row.original.role}</StatusBadge>,
  },
  { accessorKey: "action", header: "Action", cell: ({ row }) => <span className="font-mono text-[11px] font-semibold text-foreground">{row.original.action}</span> },
  { accessorKey: "resource", header: "Resource", cell: ({ row }) => <span className="font-mono text-[11px] text-muted-foreground">{row.original.resource}</span> },
  { accessorKey: "ip", header: "IP", cell: ({ row }) => <span className="font-mono text-[11px] text-muted-foreground">{row.original.ip}</span> },
  {
    accessorKey: "status",
    header: "Status",
    cell: ({ row }) => <StatusBadge tone={AUDIT_STATUS_TONES[row.original.status]}>{row.original.status}</StatusBadge>,
  },
];

export function AuditActionSelect({ value, onChange, actions }: { value: string; onChange: (v: string) => void; actions: string[] }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className="h-8 w-[200px] bg-card text-xs" aria-label="Filter by action"><SelectValue /></SelectTrigger>
      <SelectContent>
        <SelectItem value="all" className="text-xs">All actions</SelectItem>
        {actions.map((a) => (
          <SelectItem key={a} value={a} className="font-mono text-[11px]">{a}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function AuditStatusSelect({ value, onChange, width }: { value: string; onChange: (v: string) => void; width: string }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className={`h-8 ${width} bg-card text-xs`} aria-label="Filter by status"><SelectValue /></SelectTrigger>
      <SelectContent>
        <SelectItem value="all" className="text-xs">All statuses</SelectItem>
        <SelectItem value="success" className="text-xs">Success</SelectItem>
        <SelectItem value="failed" className="text-xs">Failed</SelectItem>
        <SelectItem value="warning" className="text-xs">Warning</SelectItem>
      </SelectContent>
    </Select>
  );
}

/** The distinct actions present in the log, for the action filter. */
export const auditActions = (logs: AuditLog[]) => Array.from(new Set(logs.map((l) => l.action))).sort();
