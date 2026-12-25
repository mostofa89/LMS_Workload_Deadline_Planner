"use client";

// Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)

import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { BarChart3, Sparkles, Timer, Wand2 } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { KpiOverview } from "@/components/features/planner/kpi-overview";
import { WorkloadHeatmap } from "@/components/features/planner/workload-heatmap";
import { WorkloadDistribution } from "@/components/features/planner/workload-distribution";
import { ClashDetection } from "@/components/features/planner/clash-alerts";
import { SmartPlanner } from "@/components/features/planner/smart-planner";
import { TimeTracking } from "@/components/features/planner/time-tracking";
import { TabTransition } from "@/components/common/tab-transition";

type TabKey = "overview" | "planner" | "timer";

const TAB_ALIASES: Record<string, TabKey> = {
  overview: "overview",
  planner: "planner",
  "smart-planner": "planner",
  smart: "planner",
  timer: "timer",
  tracking: "timer",
  "time-tracking": "timer",
};

function OverviewTab() {
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <div className="lg:col-span-3">
        <WorkloadHeatmap />
      </div>
      <div className="lg:col-span-2">
        <WorkloadDistribution />
      </div>
      <div className="lg:col-span-1">
        <ClashDetection />
      </div>
    </div>
  );
}

function PlannerContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const rawTab = searchParams.get("tab") ?? "overview";
  const tab: TabKey = TAB_ALIASES[rawTab] ?? "overview";

  const setTab = (next: string) => {
    router.replace(next === "overview" ? "/planner" : `/planner?tab=${next}`, { scroll: false });
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Workload Planner"
        subtitle="Balance coursework, deadlines and study capacity across the semester"
        actions={
          <>
            <Button variant="outline" className="gap-2 bg-card" onClick={() => setTab("timer")}>
              <Timer className="h-4 w-4" /> Focus timer
            </Button>
            <Button className="gap-2 bg-brand text-white hover:bg-brand/90" onClick={() => setTab("planner")}>
              <Sparkles className="h-4 w-4" /> Generate AI plan
            </Button>
          </>
        }
      />

      {/* Always-visible KPI row */}
      <KpiOverview />

      {/* Tab strip */}
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="h-10 w-fit bg-muted/70 p-1">
          <TabsTrigger value="overview" className="gap-1.5 px-3.5 text-xs data-[state=active]:bg-card data-[state=active]:shadow-sm">
            <BarChart3 className="h-3.5 w-3.5" /> Overview
          </TabsTrigger>
          <TabsTrigger value="planner" className="gap-1.5 px-3.5 text-xs data-[state=active]:bg-card data-[state=active]:shadow-sm">
            <Wand2 className="h-3.5 w-3.5" /> Smart Planner
          </TabsTrigger>
          <TabsTrigger value="timer" className="gap-1.5 px-3.5 text-xs data-[state=active]:bg-card data-[state=active]:shadow-sm">
            <Timer className="h-3.5 w-3.5" /> Time Tracking
          </TabsTrigger>
        </TabsList>

        <TabTransition tabKey={tab}>
          {tab === "overview" && <OverviewTab />}
          {tab === "planner" && <SmartPlanner />}
          {tab === "timer" && <TimeTracking />}
        </TabTransition>
      </Tabs>
    </div>
  );
}

function PlannerFallback() {
  return (
    <div className="space-y-5">
      <div className="h-9 w-64 animate-pulse rounded-lg bg-muted" />
      <div className="h-32 animate-pulse rounded-xl bg-muted" />
      <div className="h-96 animate-pulse rounded-xl bg-muted" />
    </div>
  );
}

export default function PlannerPage() {
  return (
    <Suspense fallback={<PlannerFallback />}>
      <PlannerContent />
    </Suspense>
  );
}
