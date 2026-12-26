"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/contexts/auth-context";
import { api, errorMessage } from "@/lib/api";
import { Checkbox } from "@/components/ui/checkbox";
import { DeadlineList } from "@/components/features/calendar/deadline-list";
import { CourseHeader, CourseHeaderSkeleton } from "./course-header";

export function AcademicCourse({ id }: { id: string }) {
  const { user, permissions } = useAuth();
  const client = useQueryClient();
  const course = useQuery({ queryKey: ["course", id], queryFn: () => api.getCourse(id) });
  const modules = useQuery({ queryKey: ["course-modules", id], queryFn: () => api.getCourseModules(id), enabled: course.isSuccess });
  const progress = useMutation({
    mutationFn: ({ lesson, done }: { lesson: string; done: boolean }) => api.completeLesson(lesson, done),
    onSuccess: async () => {
      await Promise.all(["course-modules", "course", "courses", "course-catalog"].map(key =>
        client.invalidateQueries({ queryKey: [key] })));
    },
  });
  if (course.isError) return <p role="alert">{errorMessage(course.error)}</p>;
  const c = course.data;
  if (!c) return <CourseHeaderSkeleton />;
  return <div className="space-y-5">
    <CourseHeader course={c} />
    {c.description && <p>{c.description}</p>}
    <dl className="grid grid-cols-2 gap-3 rounded-xl bg-card p-5 shadow-card lg:grid-cols-4">
      <div><dt>Assignments completed</dt><dd>{c.completedAssignments} / {c.totalAssignments}</dd></div>
      <div><dt>Performance</dt><dd>{c.performanceScore}% · {c.improvement > 0 ? "+" : ""}{c.improvement} pp</dd></div>
      <div><dt>Grade</dt><dd>{c.grade ?? "—"}</dd></div>
      <div><dt>Attendance</dt><dd>{c.attendance}%</dd></div>
    </dl>
    <section className="space-y-3">
      <h2 className="font-semibold">Modules · {c.progress}% complete</h2>
      {modules.isLoading && <p role="status">Loading modules…</p>}
      {modules.isError && <p role="alert">{errorMessage(modules.error)}</p>}
      {modules.data?.length === 0 && <p>No modules available.</p>}
      {progress.isError && <p role="alert">{errorMessage(progress.error)}</p>}
      {modules.data?.map(m => <article className="space-y-3 rounded-xl bg-card p-5 shadow-card" key={m.id}>
        <h3 className="font-medium">{m.title}</h3>
        {m.lessons.map(l => <label className="flex items-center gap-3" key={l.id}>
          {user?.role === "student" && <Checkbox checked={l.completed} disabled={progress.isPending}
            onCheckedChange={value => progress.mutate({ lesson: l.id, done: value === true })} />}
          {l.title}<span className="ml-auto text-xs text-muted-foreground">{l.duration}</span>
        </label>)}
      </article>)}
    </section>
    {permissions["calendar.access"] && <section className="space-y-3">
      <h2 className="font-semibold">Assessments</h2><DeadlineList section={id} />
    </section>}
  </div>;
}
