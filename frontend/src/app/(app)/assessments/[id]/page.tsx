"use client";

import { useState } from "react";
import { useParams } from "next/navigation";
import { useAuth } from "@/contexts/auth-context";
import { useQuery } from "@tanstack/react-query";
import { api, errorMessage } from "@/lib/api";
import { PageHeader } from "@/components/common/page-header";
import { Button } from "@/components/ui/button";
import { useDeadlines } from "@/components/features/calendar/deadline-list";
import { MyEstimateCard, ProjectMilestones } from "@/components/features/assignments/my-estimate-card";
import { EstimateSummaryCard } from "@/components/features/assignments/estimate-summary";
import { MilestonesDialog } from "@/components/features/instructor/milestones-dialog";

export default function AssessmentDetails() {
  const { id } = useParams<{ id: string }>();
  const { user, permissions } = useAuth();
  const [open, setOpen] = useState(false);
  const q = useDeadlines();
  const event = q.data?.find(e => e.id === "a-" + id || e.id === "ev-a-" + id);
  const section = event?.courseId;
  const staff = useQuery({
    queryKey: ["section-staff", section],
    queryFn: () => api.getStaff(section!),
    enabled: !!section && event?.type === "project_milestone" && !!permissions["courses.access"]
      && (user?.role === "teaching_assistant" || user?.role === "instructor"),
    retry: false,
  });
  if (q.isLoading) return <p role="status">Loading assessment…</p>;
  if (q.isError) return <p role="alert">{errorMessage(q.error)}</p>;
  if (!event || !user || user.role === "parent" || !permissions["calendar.access"])
    return <p role="alert">Assessment unavailable.</p>;
  const project = event.type === "project_milestone";
  const editable = staff.isSuccess && staff.data.some(row =>
    row.user_id === user.id && (row.role_key === "instructor" || row.role_key === "teaching_assistant")
      && (row.granted_capabilities === null || row.granted_capabilities.includes("assessment.update")));

  return <div key={id} className="mx-auto max-w-3xl space-y-5">
    <PageHeader title={event.title} subtitle={event.courseCode + " · Due " + new Date(event.start).toLocaleString()} />
    {event.description && <p>{event.description}</p>}
    {user.role === "student" ? <MyEstimateCard assessmentId={id} /> : <EstimateSummaryCard assessmentId={id} />}
    {project && <ProjectMilestones assessmentId={id} />}
    {project && staff.isError && <p role="alert">{errorMessage(staff.error)}</p>}
    {project && editable && <>
      <Button onClick={() => setOpen(true)}>Manage milestones</Button>
      <MilestonesDialog assessmentId={id} title={event.title} open={open} onOpenChange={setOpen} />
    </>}
  </div>;
}
