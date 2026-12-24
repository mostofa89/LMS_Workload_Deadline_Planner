"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { downloadCsv } from "@/lib/csv";
import type { ColumnDef } from "@tanstack/react-table";
import { api } from "@/lib/api";
import { ROLES } from "@/lib/constants";
import type { AuditLog } from "@/types";
import { DataTable } from "@/components/tables/data-table";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { Download, Lock } from "lucide-react";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";
import { AUDIT_COLUMNS, AuditActionSelect, AuditStatusSelect, auditActions } from "@/components/features/admin/audit-shared";

// ============================================================
// Admin — audit logs with full filtering + immutability note
// ============================================================

export function AuditLogsTable() {
  const logsQ = useQuery({ queryKey: ["audit-logs"], queryFn: () => api.getAuditLogs() });
  const logs = logsQ.data ?? [];

  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [userSearch, setUserSearch] = useState("");
  const [role, setRole] = useState("all");
  const [action, setAction] = useState("all");
  const [status, setStatus] = useState("all");

  const actions = useMemo(() => auditActions(logs), [logs]);

  const filtered = useMemo(() => {
    return logs.filter((l) => {
      if (from && l.timestamp.slice(0, 10) < from) return false;
      if (to && l.timestamp.slice(0, 10) > to) return false;
      if (!matchesSearch(userSearch, l.user)) return false;
      if (role !== "all" && l.role !== role) return false;
      if (action !== "all" && l.action !== action) return false;
      if (status !== "all" && l.status !== status) return false;
      return true;
    });
  }, [logs, from, to, userSearch, role, action, status]);

  const columns = useMemo<ColumnDef<AuditLog, unknown>[]>(() => [
    ...AUDIT_COLUMNS,
    {
      id: "details",
      header: "Details",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.details ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <button className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground transition-colors hover:text-foreground">
                view
              </button>
            </TooltipTrigger>
            <TooltipContent className="max-w-56 text-xs">{row.original.details}</TooltipContent>
          </Tooltip>
        ) : (
          <span className="text-[11px] text-muted-foreground">—</span>
        ),
    },
  ], []);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput value={userSearch} onChange={setUserSearch} placeholder="User or email…" label="Search by user" size="sm" inputClassName="w-44" />
        <div className="flex items-center gap-1.5">
          <Label htmlFor="audit-from" className="sr-only">From date</Label>
          <Input id="audit-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="h-8 w-[140px] bg-card text-xs" aria-label="From date" />
          <span className="text-[11px] text-muted-foreground">→</span>
          <Label htmlFor="audit-to" className="sr-only">To date</Label>
          <Input id="audit-to" type="date" value={to} onChange={(e) => setTo(e.target.value)} className="h-8 w-[140px] bg-card text-xs" aria-label="To date" />
        </div>
        <Select value={role} onValueChange={setRole}>
          <SelectTrigger className="h-8 w-[140px] bg-card text-xs" aria-label="Filter by role"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">All roles</SelectItem>
            {ROLES.map((r) => (
              <SelectItem key={r.role} value={r.role} className="text-xs">{r.label}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <AuditActionSelect value={action} onChange={setAction} actions={actions} />
        <AuditStatusSelect value={status} onChange={setStatus} width="w-[120px]" />

        <Button
          variant="outline"
          size="sm"
          className="ml-auto h-8 gap-1.5 bg-card text-xs"
          onClick={() => {
            downloadCsv("audit-log.csv", filtered.map((l) => ({ ...l })));
            toast.success("Audit log exported", { description: `${filtered.length} records` });
          }}
        >
          <Download className="h-3.5 w-3.5" />
          Export logs
        </Button>
      </div>

      {logsQ.isLoading ? (
        <div className="h-80 animate-pulse rounded-xl bg-muted" />
      ) : (
        <DataTable noun="entries" columns={columns} data={filtered} emptyMessage="No audit records match the filters." />
      )}

      <div className="flex items-start gap-2 rounded-lg bg-muted/60 p-3">
        <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          Audit records are immutable. Entries are hash-chained and write-once; exports are signed and
          retained for 7 years per institutional policy.
        </p>
      </div>
    </div>
  );
}
