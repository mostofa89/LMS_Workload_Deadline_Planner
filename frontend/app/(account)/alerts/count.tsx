"use client";

import {
  alertKey,
  useClashes,
  useDismissed,
  useIsPast,
} from "./clashes";

/** Number of current alerts a student hasn't dismissed. */
export function AlertCount() {
  const { data } = useClashes();

  const { dismissed } = useDismissed();

  const isPast = useIsPast();

  const count = data?.terms
    .flatMap((term) => term.alerts)
    .filter(
      (alert) =>
        !isPast(alert) && !dismissed.includes(alertKey(alert)),
    ).length;

  if (!count) return null;

  return (
    <span className="count">
      {count}
      <span className="sr-only"> active alerts</span>
    </span>
  );
}
