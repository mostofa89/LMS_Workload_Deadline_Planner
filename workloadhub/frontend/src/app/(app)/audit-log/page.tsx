"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { PageHeader } from "@/components/common/page-header";
import { AuditLogsTable } from "@/components/features/admin/audit-logs-table";
import { PageTransition } from "@/components/common/page-transition";

export default function AuditLogPage() {
  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Audit log"
        subtitle="Immutable trail of every privileged action across the platform"
      />
      <AuditLogsTable />
    </PageTransition>
  );
}
