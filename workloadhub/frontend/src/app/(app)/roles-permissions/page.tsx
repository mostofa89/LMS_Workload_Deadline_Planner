"use client";

// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)

import { PageHeader } from "@/components/common/page-header";
import { RbacMatrix } from "@/components/features/admin/rbac-matrix";
import { PageTransition } from "@/components/common/page-transition";

export default function RolesPermissionsPage() {
  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Roles & permissions"
        subtitle="Capabilities per role — the sidebar and the server API both follow this matrix"
      />
      <RbacMatrix />
    </PageTransition>
  );
}
