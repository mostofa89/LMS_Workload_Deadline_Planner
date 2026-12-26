"use client";

import { useState } from "react";

import { Dialog, Donut, QueryState } from "../_components/ui";

import { useZone } from "../dates";

import {
  Level,
  Score,
  ScoreBar,
  levelOf,
} from "./score";
import { useWarnings, type Warning } from "./warnings";

const LEVELS = [
  ["High", "#dc3c3d"],
  ["Medium", "#fbb315"],
  ["Low", "#0aac23"],
  ["Unscored", "#9ca3af"],
] as const;

export default function EarlyWarning() {
  const query = useWarnings();

  const { dateTime } = useZone();

  const [search, setSearch] = useState("");

  const [level, setLevel] = useState("");

  const [open, setOpen] = useState<Warning | null>(null);

  if (!query.data) {
    return (
      <div className="page">
        <h1>Early warning</h1>

        <div className="card">
          <QueryState query={query} />
        </div>
      </div>
    );
  }

  const { students, since, as_of } = query.data;

  const shown = students.filter(
    (student) =>
      (!level || levelOf(student) === level) &&
      student.name
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );

  const count = (name: string) =>
    students.filter((student) => levelOf(student) === name)
      .length;

  return (
    <div className="page wide">
      <h1>Early warning</h1>

      <p className="notice">
        For human review only. These scores never decide grades.
        Talk to the student before drawing conclusions.
      </p>

      <div className="with-aside">
        <div className="card">
          <div className="filters">
            <input
              type="search"
              placeholder="Search by name"
              aria-label="Search by name"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />

            <select
              aria-label="Risk level"
              value={level}
              onChange={(e) => setLevel(e.target.value)}
            >
              <option value="">All levels</option>

              {LEVELS.map(([name]) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </div>

          {shown.length ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Student</th>
                  <th scope="col">Score</th>
                  <th scope="col">Level</th>
                  <th scope="col">Last LMS data</th>
                </tr>
              </thead>

              <tbody>
                {shown.map((student) => (
                  <tr
                    key={student.student_id}
                    onClick={() => setOpen(student)}
                  >
                    <th scope="row">
                      <button type="button" className="text">
                        {student.name}
                      </button>
                    </th>

                    <td>
                      <Score student={student} />
                    </td>

                    <td>
                      <Level student={student} />
                    </td>

                    <td className="muted">
                      {student.last_observed_at
                        ? dateTime(student.last_observed_at)
                        : "None"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="muted">
              {students.length
                ? "No student matches this search."
                : "You have no students to review."}
            </p>
          )}
        </div>

        <div className="card">
          <h2>Risk distribution</h2>

          <Donut
            slices={LEVELS.map(([label, color]) => ({
              label,
              color,
              value: count(label),
            }))}
            total={String(count("High"))}
            caption="need attention"
          />

          <p className="muted">
            “Need attention” counts High. Based on deadlines from{" "}
            {dateTime(since)} to {dateTime(as_of)}.
          </p>
        </div>
      </div>

      {open && (
        <Dialog title={open.name} onClose={() => setOpen(null)}>
          <Profile student={open} />
        </Dialog>
      )}
    </div>
  );
}

function Profile({ student }: { student: Warning }) {
  return (
    <div className="stack">
      <div className="row">
        <ScoreBar student={student} />
        <Level student={student} />
      </div>

      <div>
        <h3>Why</h3>

        {student.reasons.length ? (
          <ul>
            {student.reasons.map((reason) => (
              <li key={reason.signal}>
                {reason.explanation}{" "}
                <span className="muted">
                  {reason.points} points
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">
            No warning signs in the recorded data.
          </p>
        )}
      </div>

      {student.suggested_actions.length > 0 && (
        <div>
          <h3>Suggested next steps</h3>

          <ul>
            {student.suggested_actions.map((action) => (
              <li key={action}>{action}</li>
            ))}
          </ul>
        </div>
      )}

      <p className="muted">
        Data available:{" "}
        {student.available_signals
          .join(", ")
          .replaceAll("_", " ") || "none"}
        . For human review only.
      </p>
    </div>
  );
}
