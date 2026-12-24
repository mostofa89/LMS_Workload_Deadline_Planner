"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { api } from "@/lib/api";
import type { AuditLog } from "@/types";
import { DataTable } from "@/components/tables/data-table";
import { ShieldCheck } from "lucide-react";
import { AUDIT_COLUMNS, AuditActionSelect, AuditStatusSelect, auditActions } from "@/components/features/admin/audit-shared";

// ============================================================
// Support — audit viewer (STRICTLY READ-ONLY)
// No edit affordances of any kind.
// ============================================================

export function AuditViewer() {
  const logsQ = useQuery({ queryKey: ["audit-logs"], queryFn: () => api.getAuditLogs() });
  const logs = logsQ.data ?? [];

  const [action, setAction] = useState("all");
  const [status, setStatus] = useState("all");

  const actions = useMemo(() => auditActions(logs), [logs]);

  const filtered = useMemo(
    () =>
      logs.filter((l) => {
        if (action !== "all" && l.action !== action) return false;
        if (status !== "all" && l.status !== status) return false;
        return true;
      }),
    [logs, action, status],
  );

  const columns = useMemo<ColumnDef<AuditLog, unknown>[]>(() => [
    ...AUDIT_COLUMNS,
    {
      accessorKey: "details",
      header: "Details",
      enableSorting: false,
      cell: ({ row }) => <span className="block max-w-52 truncate text-[11px] text-muted-foreground" title={row.original.details}>{row.original.details ?? "—"}</span>,
    },
  ], []);

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-2 rounded-xl border border-brand/30 bg-brand-soft/50 p-3.5" role="note">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-brand" />
        <p className="text-xs leading-relaxed text-foreground">
          Support agents have read-only access to audit records. Academic data changes are not permitted.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <AuditActionSelect value={action} onChange={setAction} actions={actions} />
        <AuditStatusSelect value={status} onChange={setStatus} width="w-[130px]" />
        <span className="text-[11px] text-muted-foreground">{filtered.length} records · view-only</span>
      </div>

      {logsQ.isLoading ? (
        <div className="h-80 animate-pulse rounded-xl bg-muted" />
      ) : (
        <DataTable noun="entries" columns={columns} data={filtered} emptyMessage="No audit records match the filters." />
      )}
    </div>
  );
}
