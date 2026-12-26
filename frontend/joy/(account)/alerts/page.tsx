"use client";

import { useAccount } from "../account";
import { QueryState } from "../_components/ui";
import { formatDate, useZone } from "../dates";

import {
  alertKey,
  useClashes,
  useDismissed,
  useIsPast,
  type Alert,
} from "./clashes";

const SEVERITY_ICON = {
  critical: "⛔",
  high: "▲",
  medium: "●",
};

export default function Alerts() {
  const query = useClashes();

  const student = useAccount().me!.roles.includes("student");

  const { dismissed, restore } = useDismissed();

  const isPast = useIsPast();

  if (!query.data) {
    const noTerm =
      (query.error as { code?: string } | null)?.code ===
      "TERM_NOT_FOUND";

    return (
      <div className="page">
        <h1>Alerts</h1>

        <div className="card">
          {noTerm ? (
            <p className="muted">{query.error!.message}</p>
          ) : (
            <QueryState query={query} />
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="page">
      <h1>Alerts</h1>

      <p className="muted">
        Deadline clashes and overloaded days or weeks. Times are
        in your time zone.
      </p>

      {query.data.terms.map((term) => {
        const past = term.alerts.filter(isPast);

        const current = term.alerts.filter(
          (alert) => !isPast(alert),
        );

        const shown = current.filter(
          (alert) => !dismissed.includes(alertKey(alert)),
        );

        const hidden = current.length - shown.length;

        return (
          <div key={term.id} className="stack">
            <h2>{term.code}</h2>

            {shown.map((alert) => (
              <AlertCard
                key={alertKey(alert)}
                alert={alert}
                student={student}
                dismissible={student}
              />
            ))}

            {!shown.length && (
              <div className="card">
                <p className="muted">
                  {hidden
                    ? "You dismissed every current alert."
                    : "No clashes detected"}
                </p>
              </div>
            )}

            {hidden > 0 && (
              <div>
                <button
                  type="button"
                  className="secondary small"
                  onClick={restore}
                >
                  Show {hidden} dismissed
                </button>
              </div>
            )}

            {past.length > 0 && (
              <details>
                <summary>
                  Earlier this term ({past.length})
                </summary>

                <div className="stack">
                  {past.map((alert) => (
                    <AlertCard
                      key={alertKey(alert)}
                      alert={alert}
                      student={student}
                    />
                  ))}
                </div>
              </details>
            )}
          </div>
        );
      })}
    </div>
  );
}

function AlertCard({
  alert,
  student,
  dismissible = false,
}: {
  alert: Alert;
  student: boolean;
  dismissible?: boolean;
}) {
  const { dateTime } = useZone();

  const { dismiss } = useDismissed();

  const courses = [
    ...new Set(alert.assessments.map((a) => a.course_code)),
  ];

  const title =
    alert.type === "deadline_clash"
      ? `${alert.assessments.map((a) => a.title).join(" and ")} are due close together`
      : alert.type === "daily_overload"
        ? `Too much work on ${formatDate(alert.date!)}`
        : `Too much work in the week of ${formatDate(alert.week_start!)}`;

  return (
    <div className="card alert" data-severity={alert.severity}>
      <div className="card-head">
        <h3>{title}</h3>

        <span className="badge">
          {SEVERITY_ICON[alert.severity]} {alert.severity}
        </span>
      </div>

      <div className="row">
        {courses.map((course) => (
          <span key={course} className="chip">
            {course}
          </span>
        ))}

        {!student && (
          <span className="muted">
            {courses.length}{" "}
            {courses.length === 1 ? "course" : "courses"} ·{" "}
            {alert.affected_students}{" "}
            {alert.affected_students === 1
              ? "student"
              : "students"}{" "}
            affected
          </span>
        )}
      </div>

      <p>
        {alert.hours === undefined
          ? `Due ${alert.within_hours} hours apart.`
          : `${alert.hours} hours of work, over the limit of ${alert.threshold_hours} hours` +
            (alert.affected_students > 1
              ? " (added up over the affected students)."
              : ".")}
      </p>

      <ul className="deadlines">
        {alert.assessments.map((a) => {
          const better = alert.suggestions?.[a.id];

          return (
            <li key={a.id}>
              <b>{a.title}</b>{" "}
              <span className="muted">
                {a.course_code} · due {dateTime(a.due_at)}
              </span>
              {better && (
                <small>
                  A better date would be {dateTime(better)}
                </small>
              )}
            </li>
          );
        })}
      </ul>

      {dismissible && (
        <div>
          <button
            type="button"
            className="secondary small"
            onClick={() => dismiss(alert)}
          >
            Dismiss for this session
          </button>
        </div>
      )}
    </div>
  );
}
