import { useSyncExternalStore } from "react";

import { useAccount, useData } from "../account";
import { addDays, useZone } from "../dates";

export type Alert = {
  type: "deadline_clash" | "daily_overload" | "weekly_overload";
  severity: "critical" | "high" | "medium";
  assessments: {
    id: string;
    title: string;
    course_code: string;
    due_at: string;
  }[];
  affected_students: number;
  within_hours?: number;
  date?: string;
  week_start?: string;
  hours?: number;
  threshold_hours?: number;
  suggestions?: Record<string, string | null>;
};

export const useClashes = () =>
  useData<{
    terms: { id: string; code: string; alerts: Alert[] }[];
  }>("/workload/clashes");

// Includes the due dates, so a rescheduled deadline raises its alert again.
export const alertKey = (alert: Alert) =>
  [
    alert.type,
    alert.date ?? alert.week_start,
    ...alert.assessments.map((a) => a.id + a.due_at),
  ].join("|");

/** Is every day the alert is about already over? */
export function useIsPast() {
  const { today, localDate } = useZone();

  return (alert: Alert) => {
    const last =
      alert.date ??
      (alert.week_start
        ? addDays(alert.week_start, 6)
        : alert.assessments
            .map((a) => localDate(a.due_at))
            .sort()
            .at(-1)!);

    return last < today();
  };
}

function subscribe(onChange: () => void) {
  window.addEventListener("alerts-dismissed", onChange);

  return () =>
    window.removeEventListener("alerts-dismissed", onChange);
}

/** Dismissed alerts stay hidden until this browser tab is closed. */
export function useDismissed() {
  const key = "dismissed-alerts:" + useAccount().me?.id;

  const dismissed: string[] = JSON.parse(
    useSyncExternalStore(
      subscribe,
      () => sessionStorage.getItem(key) ?? "[]",
      () => "[]",
    ),
  );

  function save(keys: string[]) {
    sessionStorage.setItem(key, JSON.stringify(keys));

    window.dispatchEvent(new Event("alerts-dismissed"));
  }

  return {
    dismissed,
    dismiss: (alert: Alert) =>
      save([...dismissed, alertKey(alert)]),
    restore: () => save([]),
  };
}
