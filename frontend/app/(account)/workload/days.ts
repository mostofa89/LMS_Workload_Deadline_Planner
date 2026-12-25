import {
  keepPreviousData,
  useQuery,
} from "@tanstack/react-query";

import { api } from "../api";
import { addDays, mondayOf, useZone } from "../dates";

export type Task = {
  id: string;
  title: string;
  course_code: string;
  course_title: string;
  hours: number;
  due_at: string;
};

export type Day = {
  date: string;
  hours: number;
  courses: string[];
  tasks: Task[];
  level: "light" | "moderate" | "heavy" | "overloaded";
};

type Heatmap = {
  students: number;
  days: Day[];
};

export type View = "week" | "month" | "year";

const MAX_WEEKS = 16; // per request

/** Whole weeks covering the week, month or year that contains `date`. */
export function weeksFor(view: View, date: string) {
  if (view === "week") {
    return { start: mondayOf(date), weeks: 1 };
  }

  const first =
    view === "month"
      ? date.slice(0, 7) + "-01"
      : date.slice(0, 4) + "-01-01";

  const next =
    view === "month"
      ? addDays(first, 31).slice(0, 7) + "-01"
      : Number(date.slice(0, 4)) + 1 + "-01-01";

  const start = mondayOf(first);

  return {
    start,
    weeks: Math.ceil(
      (Date.parse(next) - Date.parse(start)) / (7 * 86_400_000),
    ),
  };
}

export function useDays({
  start,
  weeks,
}: {
  start: string;
  weeks: number;
}) {
  return useQuery({
    queryKey: ["heatmap", start, weeks],
    retry: false,
    placeholderData: keepPreviousData,
    queryFn: async () => {
      const parts = await Promise.all(
        Array.from(
          { length: Math.ceil(weeks / MAX_WEEKS) },
          (_, i) =>
            api<Heatmap>(
              "/workload/heatmap?start=" +
                addDays(start, i * MAX_WEEKS * 7) +
                "&weeks=" +
                Math.min(MAX_WEEKS, weeks - i * MAX_WEEKS),
            ),
        ),
      );

      return {
        start,
        students: parts[0].students,
        days: parts.flatMap((part) => part.days),
      };
    },
  });
}

/** A task is listed on every day it takes effort; this keeps only the ones due that day. */
export function useDue() {
  const { localDate } = useZone();

  return (day: Day) =>
    day.tasks.filter(
      (task) => localDate(task.due_at) === day.date,
    );
}

export const round = (hours: number) =>
  Math.round(hours * 10) / 10;

/** Hours per course on one day; for staff, the average per student. */
export function courseHours(day: Day, students: number) {
  const hours = new Map<string, number>();

  for (const task of day.tasks) {
    hours.set(
      task.course_code,
      (hours.get(task.course_code) ?? 0) +
        task.hours / Math.max(1, students),
    );
  }

  return hours;
}
