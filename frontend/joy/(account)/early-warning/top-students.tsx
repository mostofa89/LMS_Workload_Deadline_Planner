"use client";

import Link from "next/link";

import { QueryState } from "../_components/ui";

import { Level, Score } from "./score";
import { useWarnings } from "./warnings";

/** For instructors. Shows nothing when the server doesn't allow this user to see students. */
export function TopStudents() {
  const query = useWarnings();

  const code = (query.error as { code?: string } | null)?.code;

  if (code === "PERMISSION_DENIED") return null;

  const top = query.data?.students
    .filter((student) => student.score)
    .slice(0, 3);

  return (
    <div className="card">
      <div className="card-head">
        <h2>Students to check on</h2>

        <Link href="/early-warning">See all</Link>
      </div>

      {!top ? (
        <QueryState query={query} />
      ) : top.length ? (
        <ul className="rows">
          {top.map((student) => (
            <li key={student.student_id}>
              <b>{student.name}</b>
              <Score student={student} />
              <Level student={student} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">
          No student has a warning score right now.
        </p>
      )}

      <p className="muted">
        For human review only. Scores never decide grades.
      </p>
    </div>
  );
}
