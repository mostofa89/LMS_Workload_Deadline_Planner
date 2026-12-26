"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/contexts/auth-context";
import { api, errorMessage } from "@/lib/api";
import { calendarQueryKey, eventLink } from "./calendar-utils";

export function useDeadlines() {
  const { user, permissions } = useAuth();
  return useQuery({
    queryKey: user ? calendarQueryKey("calendar-events", user.id, user.role) : ["calendar-events"],
    queryFn: api.getCalendarEvents,
    enabled: !!user && user.role !== "parent" && !!permissions["calendar.access"],
    refetchOnMount: "always",
  });
}

export function DeadlineList({ section }: { section?: string }) {
  const { user, permissions } = useAuth();
  const q = useDeadlines();
  if (!user || user.role === "parent" || !permissions["calendar.access"]) return null;
  if (q.isLoading) return <p role="status">Loading assessments…</p>;
  if (q.isError) return <p role="alert">{errorMessage(q.error)}</p>;
  const rows = q.data?.filter(e => (!section || e.courseId === section) && eventLink(e, user.role));
  if (!rows?.length) return <p>No assessment deadlines in the current calendar.</p>;
  return <ul className="divide-y rounded-xl bg-card shadow-card">{rows.map(e =>
    <li key={e.id}><Link className="flex flex-wrap justify-between gap-2 p-4 hover:bg-muted" href={eventLink(e, user.role)!}>
      <span className="font-medium">{e.courseCode} · {e.title}</span>
      <time dateTime={e.start}>{new Date(e.start).toLocaleString()}</time>
    </Link></li>)}</ul>;
}
