"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Gauge, LayoutDashboard, ScrollText, ShieldCheck, SlidersHorizontal, Users } from "lucide-react";
import { PageHeader, SectionTitle } from "@/components/common/page-header";
import { ChartCard } from "@/components/charts/chart-card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AdminKpis } from "@/components/features/admin/admin-kpis";
import { SystemHealthCards } from "@/components/features/admin/system-health";
import { UserGrowthChart, RoleDistribution } from "@/components/features/admin/overview-charts";
import { AuditFeed } from "@/components/features/admin/audit-feed";
import { UsersTable } from "@/components/features/admin/users-table";
import { RbacMatrix } from "@/components/features/admin/rbac-matrix";
import { AuditLogsTable } from "@/components/features/admin/audit-logs-table";
import { ConfigThresholds } from "@/components/features/admin/config-thresholds";
import { ConfigAcademic } from "@/components/features/admin/config-academic";
import { ConfigTemplates } from "@/components/features/admin/config-templates";
import { ConfigSettings } from "@/components/features/admin/config-settings";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { DashboardSkeleton } from "@/components/common/dashboard-skeleton";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// 20. System Administrator — /admin
// Overview | User Management | RBAC Matrix | Audit Logs | Configuration
// Tab state synced to the ?tab= query parameter.
// ============================================================

const TABS = ["overview", "users", "rbac", "audit", "config"] as const;
type AdminTab = (typeof TABS)[number];

function AdminInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const rawTab = searchParams.get("tab") ?? "";
  const tab: AdminTab = TABS.includes(rawTab as AdminTab) ? (rawTab as AdminTab) : "overview";

  const setTab = (value: string) => {
    router.replace(value === "overview" ? "/admin" : `/admin?tab=${value}`, { scroll: false });
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="System Administration"
        subtitle="Users, roles, permissions, audit trail and platform configuration"
      />

      {/* Per-role ML risk analysis — SystemLoadForecaster + anomaly detection */}
      <RolePredictions role="admin" />

      <AdminKpis />

      <Tabs value={tab} onValueChange={setTab} className="space-y-5">
        <TabsList className="h-9 bg-card p-1 shadow-card">
          <TabsTrigger value="overview" className="gap-1.5 px-3 text-xs"><LayoutDashboard className="h-3.5 w-3.5" /> Overview</TabsTrigger>
          <TabsTrigger value="users" className="gap-1.5 px-3 text-xs"><Users className="h-3.5 w-3.5" /> User Management</TabsTrigger>
          <TabsTrigger value="rbac" className="gap-1.5 px-3 text-xs"><ShieldCheck className="h-3.5 w-3.5" /> RBAC Matrix</TabsTrigger>
          <TabsTrigger value="audit" className="gap-1.5 px-3 text-xs"><ScrollText className="h-3.5 w-3.5" /> Audit Logs</TabsTrigger>
          <TabsTrigger value="config" className="gap-1.5 px-3 text-xs"><SlidersHorizontal className="h-3.5 w-3.5" /> Configuration</TabsTrigger>
        </TabsList>

        {/* ---------------- Overview ---------------- */}
        <TabsContent value="overview" className="mt-0 space-y-4">
          <SystemHealthCards />
          <FadeIn className="grid gap-4 lg:grid-cols-3">
            <ChartCard
              className="lg:col-span-2"
              title="User growth"
              description="Accounts in your institution, last six months"
            >
              <UserGrowthChart />
            </ChartCard>
            <ChartCard
              title="Role distribution"
              description="Accounts holding each role"
            >
              <RoleDistribution />
            </ChartCard>
            <ChartCard
              className="lg:col-span-3"
              title="Recent activity"
              description="Latest audited events across the platform"
            >
              <AuditFeed />
            </ChartCard>
          </FadeIn>
        </TabsContent>

        {/* ---------------- User Management ---------------- */}
        <TabsContent value="users" className="mt-0 space-y-4">
          <SectionTitle
            title="User management"
            description="Search, filter and administer platform accounts"
          />
          <UsersTable />
        </TabsContent>

        {/* ---------------- RBAC Matrix ---------------- */}
        <TabsContent value="rbac" className="mt-0 space-y-4">
          <SectionTitle
            title="RBAC permission matrix"
            description="Role-based access control across the ten platform capabilities"
          />
          <RbacMatrix />
        </TabsContent>

        {/* ---------------- Audit Logs ---------------- */}
        <TabsContent value="audit" className="mt-0 space-y-4">
          <SectionTitle
            title="Audit logs"
            description="Immutable record of privileged actions across the platform"
            actions={<Gauge className="h-4 w-4 text-muted-foreground" />}
          />
          <AuditLogsTable />
        </TabsContent>

        {/* ---------------- Configuration ---------------- */}
        <TabsContent value="config" className="mt-0 space-y-6">
          <div>
            <SectionTitle
              title="System thresholds"
              description="Guardrails applied platform-wide — changes take effect on save"
            />
            <ConfigThresholds />
          </div>
          <div className="grid gap-6 xl:grid-cols-2">
            <ConfigAcademic />
            <ConfigTemplates />
          </div>
          <ConfigSettings />
        </TabsContent>
      </Tabs>
    </div>
  );
}

export default function AdminPage() {
  return (
    <Suspense
      fallback={<DashboardSkeleton titleWidth="w-72" subtitleWidth="w-96" />}
    >
      <AdminInner />
    </Suspense>
  );
}
