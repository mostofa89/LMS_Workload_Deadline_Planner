"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { format, parseISO } from "date-fns";
import { Megaphone, Pin } from "lucide-react";
import type { Announcement, Course } from "@/types";
import { daysAgo } from "@/lib/time";
import { EmptyState } from "@/components/common/states";
import { CardListSkeleton } from "@/components/common/card-list-skeleton";

// ============================================================
// Course details · Announcements tab — course-specific
// announcements with deterministic fallbacks when the course
// has none in the seed data.
// ============================================================

function fallbackAnnouncements(course: Course): Announcement[] {
  return [
    {
      id: `${course.id}-an1`,
      title: `${course.code} midterm revision session scheduled`,
      body: `A revision session for ${course.name} is scheduled in the week before the midterm. Please bring your questions on ${course.objectives[0]?.toLowerCase().trim() ?? "the latest topics"} and any lab exercises you would like to revisit.`,
      author: course.instructor,
      scope: "course",
      courseCode: course.code,
      at: daysAgo(2, 10),
      priority: "normal",
    },
    {
      id: `${course.id}-an2`,
      title: "Grading rubric published for the next assessment",
      body: `The grading rubric for the next ${course.code} assessment is now available in the course resources. Review the criteria and the late policy carefully before you submit — rubrics are applied exactly as published.`,
      author: course.instructor,
      scope: "course",
      courseCode: course.code,
      at: daysAgo(5, 14),
      priority: "important",
    },
  ];
}

export function CourseAnnouncementsTab({
  course,
  announcements,
  loading,
}: {
  course: Course;
  announcements: Announcement[];
  loading: boolean;
}) {
  if (loading) return <CardListSkeleton />;

  const items = [...announcements].sort((a, b) => {
    if (a.priority !== b.priority) return a.priority === "important" ? -1 : 1;
    return +parseISO(b.at) - +parseISO(a.at);
  });

  if (items.length === 0) {
    return (
      <EmptyState
        icon={Megaphone}
        title="No announcements yet"
        description="Updates from your instructor for this course will appear here."
      />
    );
  }

  return (
    <div className="space-y-3">
      {items.map((a) => (
        <article
          key={a.id}
          className="rounded-xl border border-border/70 bg-card p-4 shadow-card transition-shadow hover:shadow-card-hover"
        >
          <div className="flex items-start gap-2">
            {a.priority === "important" && (
              <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-danger" aria-label="Important" />
            )}
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <h3 className="text-[13px] font-semibold text-foreground">{a.title}</h3>
                {a.pinned && <Pin className="h-3 w-3 shrink-0 text-muted-foreground" aria-label="Pinned" />}
              </div>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{a.body}</p>
              <p className="mt-2 text-[11px] text-muted-foreground">
                {a.author} · {format(parseISO(a.at), "EEEE, MMM d · HH:mm")}
              </p>
            </div>
          </div>
        </article>
      ))}
    </div>
  );
}

export { fallbackAnnouncements };
