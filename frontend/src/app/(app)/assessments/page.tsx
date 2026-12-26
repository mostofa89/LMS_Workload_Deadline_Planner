"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)

import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { AssessmentsTable } from "@/components/features/instructor/assessments-table";
import { CreateAssessmentDialog } from "@/components/features/instructor/create-assessment-dialog";
import { GradingQueueCard } from "@/components/features/instructor/grading-queue-card";
import { PageTransition } from "@/components/common/page-transition";

// Assessments — creation, scheduling and submission tracking.
// Grading opens from here (the queue is the second tab), per the
// information architecture: not every screen is a sidebar link.
// ?tab=grading deep-links straight into the queue (used by the TA workspace).
import { DeadlineList } from "@/components/features/calendar/deadline-list";

export default function AssessmentsPage() {
  if (process.env.NEXT_PUBLIC_FULL_LMS === "true") return <FullAssessments />;
  return <div className="space-y-5"><PageHeader title="Assessments" subtitle="Open a deadline to see effort estimates and project milestones." /><DeadlineList /></div>;
}

function FullAssessments() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tab = searchParams.get("tab") === "grading" ? "grading" : "assessments";
  const setTab = (value: string) => {
    router.replace(value === "assessments" ? "/assessments" : `/assessments?tab=${value}`, { scroll: false });
  };
  const [createOpen, setCreateOpen] = useState(false);
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Assessments"
        subtitle="Assignments, quizzes and exams across your courses — grading queue included"
        actions={
          <Button size="sm" className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90" onClick={() => setCreateOpen(true)}>
            <Plus className="h-3.5 w-3.5" /> New assessment
          </Button>
        }
      />
      <Tabs value={tab} onValueChange={setTab} className="space-y-4">
        <TabsList className="h-9 rounded-lg bg-muted p-1">
          <TabsTrigger value="assessments" className="rounded-md px-3 text-xs">Assessments</TabsTrigger>
          <TabsTrigger value="grading" className="rounded-md px-3 text-xs">Grading queue</TabsTrigger>
        </TabsList>
        <TabsContent value="assessments" className="mt-0 space-y-4">
          <AssessmentsTable onCreateClick={() => setCreateOpen(true)} />
        </TabsContent>
        <TabsContent value="grading" className="mt-0 space-y-4">
          <GradingQueueCard />
        </TabsContent>
      </Tabs>
      <CreateAssessmentDialog open={createOpen} onOpenChange={setCreateOpen} courses={coursesQ.data ?? []} />
    </PageTransition>
  );
}
