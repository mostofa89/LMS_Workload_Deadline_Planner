"use client";

// Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { BookUser, Inbox, LayoutDashboard, ScrollText } from "lucide-react";
import { PageHeader, SectionTitle } from "@/components/common/page-header";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { SupportKpis } from "@/components/features/support/support-kpis";
import { TicketsWorkspace } from "@/components/features/support/tickets-workspace";
import { UserLookup } from "@/components/features/support/user-lookup";
import { AuditViewer } from "@/components/features/support/audit-viewer";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { ExtensionDisputes } from "@/components/features/support/extension-disputes";
import { DashboardSkeleton } from "@/components/common/dashboard-skeleton";

// ============================================================
// 21. Support / Helpdesk — /support
// Tickets | User Lookup | Audit Viewer (read-only)
// Tab state synced to the ?tab= query parameter.
// Role scope: no permission to change academic data anywhere.
// ============================================================

const TABS = ["tickets", "users", "audit"] as const;
type SupportTab = (typeof TABS)[number];

function SupportInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const rawTab = searchParams.get("tab") ?? "";
  const tab: SupportTab = TABS.includes(rawTab as SupportTab) ? (rawTab as SupportTab) : "tickets";

  const ticketsQ = useQuery({ queryKey: ["tickets"], queryFn: () => api.getTickets() });

  const setTab = (value: string) => {
    router.replace(value === "tickets" ? "/support" : `/support?tab=${value}`, { scroll: false });
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Helpdesk"
        subtitle="Ticket resolution, account lookups and read-only audit access"
      />
      <RolePredictions role="support" />

      {ticketsQ.isLoading || !ticketsQ.data ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-28 rounded-xl" />)}
        </div>
      ) : (
        <SupportKpis tickets={ticketsQ.data} />
      )}

      <Tabs value={tab} onValueChange={setTab} className="space-y-5">
        <TabsList className="h-9 bg-card p-1 shadow-card">
          <TabsTrigger value="tickets" className="gap-1.5 px-3 text-xs"><Inbox className="h-3.5 w-3.5" /> Tickets</TabsTrigger>
          <TabsTrigger value="users" className="gap-1.5 px-3 text-xs"><BookUser className="h-3.5 w-3.5" /> User Lookup</TabsTrigger>
          <TabsTrigger value="audit" className="gap-1.5 px-3 text-xs"><ScrollText className="h-3.5 w-3.5" /> Audit Viewer</TabsTrigger>
        </TabsList>

        <TabsContent value="tickets" className="mt-0 space-y-5">
          <TicketsWorkspace />
          {/* F7: Help Desk reviews disputed extension decisions */}
          <ExtensionDisputes />
        </TabsContent>

        <TabsContent value="users" className="mt-0 space-y-4">
          <SectionTitle
            title="User lookup"
            description="Directory search with identity actions only — account data is read-only"
            actions={<LayoutDashboard className="hidden h-4 w-4 text-muted-foreground" />}
          />
          <UserLookup />
        </TabsContent>

        <TabsContent value="audit" className="mt-0 space-y-4">
          <SectionTitle
            title="Audit viewer"
            description="Immutable platform event history — read-only"
          />
          <AuditViewer />
        </TabsContent>
      </Tabs>
    </div>
  );
}

export default function SupportPage() {
  return (
    <Suspense
      fallback={<DashboardSkeleton titleWidth="w-64" subtitleWidth="w-80" />}
    >
      <SupportInner />
    </Suspense>
  );
}
