"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { useCallback, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { BookX } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import type { Module } from "@/types";
import { EmptyState, TableSkeleton } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CourseHeader, CourseHeaderSkeleton } from "@/components/features/courses/course-header";
import { CourseOverviewTab } from "@/components/features/courses/course-overview-tab";
import { CourseModulesTab, synthModulesFor } from "@/components/features/courses/course-modules-tab";
import { CourseAssignmentsTab } from "@/components/features/courses/course-assignments-tab";
import { CourseAnnouncementsTab, fallbackAnnouncements } from "@/components/features/courses/course-announcements-tab";
import { CourseDiscussionsTab } from "@/components/features/courses/course-discussions-tab";
import { CourseResourcesTab } from "@/components/features/courses/course-resources-tab";
import { CourseGradesTab } from "@/components/features/courses/course-grades-tab";

// ============================================================
// Course details — banner header + seven lazy-rendered tabs.
// Lesson/module completion state lives here so it survives
// tab switches; content mounts on first visit only.
// ============================================================

const TABS = [
  { value: "overview", label: "Overview" },
  { value: "modules", label: "Modules" },
  { value: "assignments", label: "Assignments" },
  { value: "announcements", label: "Announcements" },
  { value: "discussions", label: "Discussions" },
  { value: "resources", label: "Resources" },
  { value: "grades", label: "Grades" },
] as const;

type TabValue = (typeof TABS)[number]["value"];

import { AcademicCourse } from "@/components/features/courses/academic-course";

export default function CourseDetailsPage() {
  const { id } = useParams<{ id: string }>();
  if (process.env.NEXT_PUBLIC_FULL_LMS === "true") return <FullCourse />;
  return <AcademicCourse key={id} id={id} />;
}

function FullCourse() {
  const params = useParams<{ id: string }>();
  const courseId = params.id;

  const courseQ = useQuery({ queryKey: ["course", courseId], queryFn: () => api.getCourse(courseId) });
  const assignmentsQ = useQuery({ queryKey: ["assignments"], queryFn: api.getAssignments });
  const modulesQ = useQuery({
    queryKey: ["course-modules", courseId],
    queryFn: () => api.getCourseModules(courseId),
  });
  const announcementsQ = useQuery({ queryKey: ["announcements"], queryFn: api.getAnnouncements });
  const discussionsQ = useQuery({ queryKey: ["discussions"], queryFn: api.getDiscussions });

  const [tab, setTab] = useState<TabValue>("overview");
  const [visited, setVisited] = useState<Set<TabValue>>(() => new Set<TabValue>(["overview"]));
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});

  const handleTabChange = useCallback((value: string) => {
    setTab(value as TabValue);
    setVisited((prev) => {
      if (prev.has(value as TabValue)) return prev;
      const next = new Set(prev);
      next.add(value as TabValue);
      return next;
    });
  }, []);

  const handleToggleLesson = useCallback((lessonId: string, next: boolean, lessonTitle: string) => {
    setOverrides((prev) => ({ ...prev, [lessonId]: next }));
    if (next) {
      toast.success("Lesson completed", { description: `“${lessonTitle}” marked as done.` });
    } else {
      toast.info("Lesson reopened", { description: `“${lessonTitle}” marked as not done.` });
    }
  }, []);

  const handleToggleModule = useCallback((module: Module, next: boolean) => {
    setOverrides((prev) => {
      const nextOverrides = { ...prev, [module.id]: next };
      for (const lesson of module.lessons) nextOverrides[lesson.id] = next;
      return nextOverrides;
    });
    if (next) {
      toast.success("Module completed", { description: `All lessons in “${module.title}” marked as done.` });
    } else {
      toast.info("Module reopened", { description: `“${module.title}” is back in progress.` });
    }
  }, []);

  const course = courseQ.data;

  const courseAssignments = useMemo(
    () => (assignmentsQ.data ?? []).filter((a) => a.courseId === courseId),
    [assignmentsQ.data, courseId],
  );

  const modules: Module[] = useMemo(() => {
    if (modulesQ.data && modulesQ.data.length > 0) return modulesQ.data;
    if (course) return synthModulesFor(course);
    return [];
  }, [modulesQ.data, course]);

  const courseAnnouncements = useMemo(() => {
    if (!course) return [];
    const own = (announcementsQ.data ?? []).filter((a) => a.courseCode === course.code);
    return own.length > 0 ? own : fallbackAnnouncements(course);
  }, [announcementsQ.data, course]);

  const courseDiscussions = useMemo(
    () => (discussionsQ.data ?? []).filter((d) => d.courseId === courseId),
    [discussionsQ.data, courseId],
  );

  if (courseQ.isLoading) {
    return (
      <div className="space-y-4">
        <CourseHeaderSkeleton />
        <Skeleton className="h-9 w-full max-w-xl rounded-lg" />
        <TableSkeleton rows={3} />
      </div>
    );
  }

  if (!course) {
    return (
      <EmptyState
        icon={BookX}
        title="Course not found"
        description={`We couldn't find a course with id “${courseId}”. It may have been unpublished or the link is incorrect.`}
        action={
          <Button asChild size="sm" className="bg-brand text-white hover:bg-brand/90">
            <Link href="/courses">Back to my courses</Link>
          </Button>
        }
      />
    );
  }

  return (
    <div className="space-y-4">
      <CourseHeader course={course} />

      <Tabs value={tab} onValueChange={handleTabChange} className="gap-4">
        <TabsList className="h-9 w-full justify-start overflow-x-auto bg-card p-1 shadow-card scroll-slim sm:w-fit">
          {TABS.map((t) => (
            <TabsTrigger key={t.value} value={t.value} className="min-w-fit px-3 text-xs">
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>

        <TabsContent value="overview" forceMount className={tab === "overview" ? "mt-0" : "hidden"}>
          {visited.has("overview") && (
            <CourseOverviewTab
              course={course}
              assignments={assignmentsQ.data ?? []}
              loadingAssignments={assignmentsQ.isLoading}
            />
          )}
        </TabsContent>

        <TabsContent value="modules" forceMount className={tab === "modules" ? "mt-0" : "hidden"}>
          {visited.has("modules") && (
            <CourseModulesTab
              modules={modules}
              overrides={overrides}
              loading={modulesQ.isLoading && !course}
              onToggleLesson={handleToggleLesson}
              onToggleModule={handleToggleModule}
            />
          )}
        </TabsContent>

        <TabsContent value="assignments" forceMount className={tab === "assignments" ? "mt-0" : "hidden"}>
          {visited.has("assignments") && (
            <CourseAssignmentsTab assignments={courseAssignments} loading={assignmentsQ.isLoading} />
          )}
        </TabsContent>

        <TabsContent value="announcements" forceMount className={tab === "announcements" ? "mt-0" : "hidden"}>
          {visited.has("announcements") && (
            <CourseAnnouncementsTab
              course={course}
              announcements={courseAnnouncements}
              loading={announcementsQ.isLoading}
            />
          )}
        </TabsContent>

        <TabsContent value="discussions" forceMount className={tab === "discussions" ? "mt-0" : "hidden"}>
          {visited.has("discussions") && (
            <CourseDiscussionsTab
              discussions={courseDiscussions}
              loading={discussionsQ.isLoading}
              courseCode={course.code}
            />
          )}
        </TabsContent>

        <TabsContent value="resources" forceMount className={tab === "resources" ? "mt-0" : "hidden"}>
          {visited.has("resources") && (
            <CourseResourcesTab
              course={course}
              modules={modules}
              assignments={courseAssignments}
              loadingModules={modulesQ.isLoading && !course}
              loadingAssignments={assignmentsQ.isLoading}
            />
          )}
        </TabsContent>

        <TabsContent value="grades" forceMount className={tab === "grades" ? "mt-0" : "hidden"}>
          {visited.has("grades") && (
            <CourseGradesTab course={course} assignments={courseAssignments} loading={assignmentsQ.isLoading} />
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
