"use client";

// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
// Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)

import { PageHeader } from "@/components/common/page-header";
import { UsersTable } from "@/components/features/admin/users-table";
import { PageTransition } from "@/components/common/page-transition";

export default function UsersPage() {
  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Users"
        subtitle="Everyone with access to the institution's WorkloadHub workspace"
      />
      <UsersTable />
    </PageTransition>
  );
}
