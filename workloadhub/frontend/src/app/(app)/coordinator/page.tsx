"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, Grid3x3, LayoutDashboard } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/badges";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { greetingForHour } from "@/components/features/instructor/instructor-shared";
import { CoordinatorKpis } from "@/components/features/coordinator/coordinator-kpis";
import { OverviewTab } from "@/components/features/coordinator/overview-tab";
import { HeatmapTab } from "@/components/features/coordinator/heatmap-tab";
import { SwapRequestsTab } from "@/components/features/coordinator/swap-requests-tab";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { TabTransition } from "@/components/common/tab-transition";

type TabKey = "overview" | "heatmap" | "swaps";

const TAB_ALIASES: Record<string, TabKey> = {
  overview: "overview",
  heatmap: "heatmap",
  "deadline-heatmap": "heatmap",
  swaps: "swaps",
  "swap-requests": "swaps",
};

function CoordinatorContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user } = useAuth();
  const semesterQ = useQuery({ queryKey: ["semester"], queryFn: async () => api.getSemester() });

  const rawTab = searchParams.get("tab") ?? "overview";
  const tab: TabKey = TAB_ALIASES[rawTab] ?? "overview";

  const setTab = (next: string) => {
    router.replace(next === "overview" ? "/coordinator" : `/coordinator?tab=${next}`, { scroll: false });
  };

  const greeting = greetingForHour(new Date().getHours());
  const name = user?.name ?? "Marcus Oyelaran";

  return (
    <div className="space-y-5">
      <PageHeader
        title={`${greeting}, ${name.split(" ").slice(-1)[0]}`}
        subtitle="Course Coordinator · Computer Science — cross-course workload, deadlines and instructor coordination"
        actions={
          semesterQ.data ? (
            <div className="flex items-center gap-2">
              <StatusBadge tone="brand">{semesterQ.data.current}</StatusBadge>
              <StatusBadge tone="neutral" dot={false}>
                Week {semesterQ.data.weeksElapsed} of {semesterQ.data.weeksTotal}
              </StatusBadge>
            </div>
          ) : (
            <Skeleton className="h-5 w-36 rounded-full" />
          )
        }
      />
      <RolePredictions role="coordinator" />

      {/* Always-visible KPI row */}
      <CoordinatorKpis />

      {/* Tab strip via URL ?tab= */}
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="h-10 w-fit bg-muted/70 p-1">
          <TabsTrigger value="overview" className="gap-1.5 px-3.5 text-xs data-[state=active]:bg-card data-[state=active]:shadow-sm">
            <LayoutDashboard className="h-3.5 w-3.5" /> Overview
          </TabsTrigger>
          <TabsTrigger value="heatmap" className="gap-1.5 px-3.5 text-xs data-[state=active]:bg-card data-[state=active]:shadow-sm">
            <Grid3x3 className="h-3.5 w-3.5" /> Deadline Heatmap
          </TabsTrigger>
          <TabsTrigger value="swaps" className="gap-1.5 px-3.5 text-xs data-[state=active]:bg-card data-[state=active]:shadow-sm">
            <ArrowLeftRight className="h-3.5 w-3.5" /> Swap Requests
          </TabsTrigger>
        </TabsList>

        <TabTransition tabKey={tab}>
          {tab === "overview" && <OverviewTab />}
          {tab === "heatmap" && <HeatmapTab />}
          {tab === "swaps" && <SwapRequestsTab />}
        </TabTransition>
      </Tabs>
    </div>
  );
}

function CoordinatorFallback() {
  return (
    <div className="space-y-5">
      <div className="h-9 w-72 animate-pulse rounded-lg bg-muted" />
      <div className="h-24 animate-pulse rounded-xl bg-muted" />
      <div className="h-96 animate-pulse rounded-xl bg-muted" />
    </div>
  );
}

export default function CoordinatorPage() {
  return (
    <Suspense fallback={<CoordinatorFallback />}>
      <CoordinatorContent />
    </Suspense>
  );
}
