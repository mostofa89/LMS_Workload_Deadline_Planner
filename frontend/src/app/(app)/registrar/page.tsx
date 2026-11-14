"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { Suspense, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { motion } from "framer-motion";
import { CalendarDays, LayoutGrid, Plus, Send, Table2 } from "lucide-react";
import { PageHeader, SectionTitle } from "@/components/common/page-header";
import { ChartCard } from "@/components/charts/chart-card";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { api, errorMessage } from "@/lib/api";
import type { Exam } from "@/types";
import { RegistrarKpis } from "@/components/features/registrar/registrar-kpis";
import { ClashInterface } from "@/components/features/registrar/clash-interface";
import { ScheduleGrid } from "@/components/features/registrar/schedule-grid";
import { RoomUtilization } from "@/components/features/registrar/room-utilization";
import { InvigilatorsTable } from "@/components/features/registrar/invigilators-table";
import { ExamTimetable } from "@/components/features/registrar/exam-timetable";
import { CreateExamForm } from "@/components/features/registrar/create-exam-form";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { DashboardSkeleton } from "@/components/common/dashboard-skeleton";

// ============================================================
// 19. Examination Control — /registrar (Exam Controller)
// Overview (clash detection) | Timetable | Create Exam
// Tab state synced to the ?tab= query parameter.
// ============================================================

const TABS = ["overview", "timetable", "create"] as const;
type RegistrarTab = (typeof TABS)[number];

function RegistrarInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryClient = useQueryClient();

  const rawTab = searchParams.get("tab") ?? "";
  const tab: RegistrarTab = TABS.includes(rawTab as RegistrarTab) ? (rawTab as RegistrarTab) : "overview";

  const examsQ = useQuery({ queryKey: ["exams"], queryFn: () => api.getExams() });
  const [publishOpen, setPublishOpen] = useState(false);
  const [publishedBanner, setPublishedBanner] = useState(false);
  const exams = useMemo(() => examsQ.data ?? [], [examsQ.data]);
  const termName = exams[0]?.term ?? "";

  const setTab = (value: string) => {
    router.replace(value === "overview" ? "/registrar" : `/registrar?tab=${value}`, { scroll: false });
  };

  // A clash means shared students sit two exams at once: the fix is a new date or time.
  const resolveClash = (exam: Exam) => {
    toast.info(`Reschedule ${exam.courseCode}`, { description: `Pick a new date or time; it clashes with ${exam.clashWith ?? "another exam"}.` });
    setTab("create");
  };

  const publishMut = useMutation({
    mutationFn: () => api.publishExamSchedule(true),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["exams"] });
      setPublishedBanner(true);
      setPublishOpen(false);
      toast.success("Exam schedule published", { description: "Published to student portals." });
    },
    onError: (e) => toast.error("Publishing failed", { description: errorMessage(e) }),
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title={termName ? `Examination Control — ${termName}` : "Examination Control"}
        subtitle="Schedule, clash detection and publication for the examination period"
        actions={
          <>
            <Button
              size="sm"
              className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90"
              disabled={publishMut.isPending}
              onClick={() => setPublishOpen(true)}
            >
              <Send className="h-3.5 w-3.5" />
              Publish exam schedule
            </Button>
          </>
        }
      />

      {/* Per-role ML risk analysis — ExamConflictRisk with statistical charts */}
      <RolePredictions role="registrar" />

      {publishedBanner && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex items-center gap-2 rounded-xl border border-success/40 bg-success-soft/70 px-4 py-3"
          role="status"
        >
          <Send className="h-4 w-4 shrink-0 text-success" />
          <p className="text-xs font-medium text-foreground">
            {termName} examination timetable published · visible to students
          </p>
        </motion.div>
      )}

      {examsQ.isLoading || !examsQ.data ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-28 rounded-xl" />)}
        </div>
      ) : (
        <RegistrarKpis exams={exams} />
      )}

      <Tabs value={tab} onValueChange={setTab} className="space-y-5">
        <TabsList className="h-9 bg-card p-1 shadow-card">
          <TabsTrigger value="overview" className="gap-1.5 px-3 text-xs"><LayoutGrid className="h-3.5 w-3.5" /> Overview</TabsTrigger>
          <TabsTrigger value="timetable" className="gap-1.5 px-3 text-xs"><Table2 className="h-3.5 w-3.5" /> Timetable</TabsTrigger>
          <TabsTrigger value="create" className="gap-1.5 px-3 text-xs"><Plus className="h-3.5 w-3.5" /> Create Exam</TabsTrigger>
        </TabsList>

        {/* ---------------- Overview ---------------- */}
        <TabsContent value="overview" className="mt-0 space-y-4">
          <div>
            <SectionTitle
              title="Clash detection"
              description="Room, time and capacity conflicts that must be resolved before publication"
            />
            {examsQ.isLoading || !examsQ.data ? (
              <Skeleton className="h-32 w-full rounded-xl" />
            ) : (
              <ClashInterface exams={exams} onResolve={resolveClash} />
            )}
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <ChartCard
              className="lg:col-span-2"
              title="Exam schedule grid"
              description="Date rows × room columns — one glance at the whole examination period"
            >
              {examsQ.isLoading || !examsQ.data ? (
                <Skeleton className="h-64 w-full" />
              ) : (
                <ScheduleGrid exams={exams} />
              )}
            </ChartCard>

            <ChartCard
              title="Room utilization"
              description="Seats filled vs capacity per examination venue"
            >
              {examsQ.isLoading || !examsQ.data ? (
                <Skeleton className="h-48 w-full" />
              ) : (
                <RoomUtilization exams={exams} />
              )}
            </ChartCard>

            <ChartCard
              className="lg:col-span-3"
              title="Invigilator assignments"
              description="Staff duty roster for each exam sitting"
            >
              {examsQ.isLoading || !examsQ.data ? (
                <Skeleton className="h-56 w-full" />
              ) : (
                <InvigilatorsTable exams={exams} />
              )}
            </ChartCard>
          </div>
        </TabsContent>

        {/* ---------------- Timetable ---------------- */}
        <TabsContent value="timetable" className="mt-0 space-y-4">
          <SectionTitle
            title="Exam timetable"
            description="Complete examination schedule — publish when clashes are resolved"
            actions={<CalendarDays className="h-4 w-4 text-muted-foreground" />}
          />
          {examsQ.isLoading || !examsQ.data ? (
            <Skeleton className="h-96 w-full rounded-xl" />
          ) : (
            <ExamTimetable exams={exams} publishing={publishMut.isPending} onPublishClick={() => setPublishOpen(true)} />
          )}
        </TabsContent>

        {/* ---------------- Create Exam ---------------- */}
        <TabsContent value="create" className="mt-0">
          <div className="max-w-3xl">
            <SectionTitle
              title="Create exam"
              description="New exams are added as drafts — conflicts are checked against the current schedule"
            />
            <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
              <CreateExamForm />
            </div>
          </div>
        </TabsContent>
      </Tabs>

      {/* Publication confirmation */}
      <AlertDialog open={publishOpen} onOpenChange={setPublishOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Publish exam schedule?</AlertDialogTitle>
            <AlertDialogDescription>
              All scheduled exams for {termName} will be published, including any you confirmed despite clashes. Students will see
              their personal timetable and get a notification.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="text-xs">Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-brand text-xs text-white hover:bg-brand/90"
              disabled={publishMut.isPending}
              onClick={(e) => {
                e.preventDefault();
                publishMut.mutate();
              }}
            >
              {publishMut.isPending ? "Publishing…" : "Publish to student portals"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

export default function RegistrarPage() {
  return (
    <Suspense
      fallback={<DashboardSkeleton titleWidth="w-72" subtitleWidth="w-96" />}
    >
      <RegistrarInner />
    </Suspense>
  );
}
