"use client";

import { useState, type KeyboardEvent } from "react";

import { QueryState } from "../_components/ui";
import { addDays, formatDate, useZone } from "../dates";

import {
  courseHours,
  round,
  useDays,
  useDue,
  weeksFor,
  type Day,
  type Task,
  type View,
} from "./days";

type Measure = "hours" | "deadlines";

type Cell = {
  id: string;
  name: string;
  hours: number;
  due: Task[];
  day?: Day;
};

const WEEKDAYS = [
  "Mon",
  "Tue",
  "Wed",
  "Thu",
  "Fri",
  "Sat",
  "Sun",
];

const plural = (n: number, word: string) =>
  `${n} ${word}${n === 1 ? "" : "s"}`;

const describe = (cell: Cell) =>
  `${cell.name}: ${plural(round(cell.hours), "hour")}, ` +
  plural(cell.due.length, "deadline");

export function HeatmapCard({
  title,
  measure,
}: {
  title: string;
  measure: Measure;
}) {
  const [view, setView] = useState<View>("week");

  return (
    <div className="card">
      <div className="card-head">
        <h2>{title}</h2>

        <div
          className="toggle"
          role="group"
          aria-label="Time range"
        >
          {(["week", "month", "year"] as const).map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={view === name}
              onClick={() => setView(name)}
            >
              {name}
            </button>
          ))}
        </div>
      </div>

      <Range key={view} view={view} measure={measure} />
    </div>
  );
}

function Range({
  view,
  measure,
}: {
  view: View;
  measure: Measure;
}) {
  const today = useZone().today();

  const due = useDue();

  const [date, setDate] = useState(today);

  const query = useDays(weeksFor(view, date));

  const [active, setActive] = useState<Cell | null>(null);

  if (!query.data) {
    return <QueryState query={query} />;
  }

  const { start, students } = query.data;

  // Read the period from the loaded data, so the old grid stays intact while the next one loads.
  const period =
    view === "week"
      ? ""
      : addDays(start, 10).slice(0, view === "month" ? 7 : 4);

  const days = query.data.days.filter((day) =>
    day.date.startsWith(period),
  );

  const label =
    view === "week"
      ? `${formatDate(start, { day: "numeric", month: "short" })} – ` +
        formatDate(addDays(start, 6), {
          day: "numeric",
          month: "short",
          year: "numeric",
        })
      : view === "month"
        ? formatDate(period + "-01", {
            month: "long",
            year: "numeric",
          })
        : period;

  function step(direction: 1 | -1) {
    setActive(null);

    setDate(
      view === "week"
        ? addDays(date, 7 * direction)
        : addDays(
            date.slice(0, 7) + "-01",
            direction === 1 ? 31 : -1,
          ),
    );
  }

  const empty = !days.some((day) =>
    measure === "hours" ? day.tasks.length : due(day).length,
  );

  return (
    <>
      <div className="card-head">
        <b aria-live="polite">{label}</b>

        {view !== "year" && (
          <div className="row">
            <button
              type="button"
              className="secondary small"
              aria-label={`Previous ${view}`}
              onClick={() => step(-1)}
            >
              ←
            </button>

            <button
              type="button"
              className="secondary small"
              onClick={() => {
                setActive(null);
                setDate(today);
              }}
            >
              This {view}
            </button>

            <button
              type="button"
              className="secondary small"
              aria-label={`Next ${view}`}
              onClick={() => step(1)}
            >
              →
            </button>
          </div>
        )}
      </div>

      {query.error && <p role="alert">{query.error.message}</p>}

      <div
        className="heat-wrap"
        aria-busy={query.isPlaceholderData}
        data-stale={query.isPlaceholderData}
      >
        {view === "month" ? (
          <MonthGrid
            days={days}
            measure={measure}
            today={today}
            active={active}
            onActive={setActive}
          />
        ) : (
          <CourseGrid
            days={days}
            students={students}
            byMonth={view === "year"}
            measure={measure}
            today={today}
            active={active}
            onActive={setActive}
          />
        )}
      </div>

      {empty ? (
        <p className="muted">
          {measure === "hours"
            ? `No study hours in this ${view}.`
            : `No deadlines in this ${view}.`}
        </p>
      ) : (
        <Details cell={active} />
      )}

      {measure === "hours" && students > 1 && (
        <p className="muted">
          Hours are the average per student, across {students}{" "}
          students.
        </p>
      )}

      {measure === "deadlines" && !empty && (
        <DeadlineSummary days={days} />
      )}
    </>
  );
}

/** Arrow keys move between cells; Tab leaves the grid. */
function moveFocus(event: KeyboardEvent<HTMLTableElement>) {
  const [x, y] = {
    ArrowLeft: [-1, 0],
    ArrowRight: [1, 0],
    ArrowUp: [0, -1],
    ArrowDown: [0, 1],
  }[event.key] ?? [0, 0];

  const cell = (event.target as HTMLElement).closest("td");

  const row = cell?.parentElement as
    HTMLTableRowElement | undefined;

  if (!cell || !row || (!x && !y)) return;

  event.preventDefault();

  event.currentTarget.rows[row.rowIndex + y]?.cells[
    cell.cellIndex + x
  ]
    ?.querySelector("button")
    ?.focus();
}

type GridProps = {
  days: Day[];
  measure: Measure;
  today: string;
  active: Cell | null;
  onActive: (cell: Cell) => void;
};

function HeatCell({
  cell,
  value,
  max,
  tabbable,
  current,
  caption,
  onActive,
}: {
  cell: Cell;
  value: number;
  max: number;
  tabbable: boolean;
  current: boolean;
  caption?: string;
  onActive: (cell: Cell) => void;
}) {
  return (
    <button
      type="button"
      className="heat"
      data-step={value ? Math.ceil((value / max) * 5) : 0}
      data-current={current}
      tabIndex={tabbable ? 0 : -1}
      aria-label={describe(cell)}
      onMouseEnter={() => onActive(cell)}
      onFocus={() => onActive(cell)}
    >
      {caption && <small>{caption}</small>}
      {value ? round(value) : "·"}
    </button>
  );
}

function CourseGrid({
  days,
  students,
  byMonth,
  measure,
  today,
  active,
  onActive,
}: GridProps & { students: number; byMonth: boolean }) {
  const due = useDue();

  const columnOf = (date: string) =>
    byMonth ? date.slice(0, 7) : date;

  const columns = [
    ...new Set(days.map((day) => columnOf(day.date))),
  ];

  const titles = new Map<string, string>();

  const cells = new Map<string, Cell>();

  for (const day of days) {
    const column = columnOf(day.date);

    const dueToday = due(day);

    for (const task of day.tasks) {
      titles.set(task.course_code, task.course_title);
    }

    for (const [course, hours] of courseHours(day, students)) {
      const id = course + "|" + column;

      const cell = cells.get(id);

      cells.set(id, {
        id,
        name:
          course +
          ", " +
          (byMonth
            ? formatDate(column + "-01", { month: "long" })
            : formatDate(column)),
        hours: (cell?.hours ?? 0) + hours,
        due: [
          ...(cell?.due ?? []),
          ...dueToday.filter(
            (task) => task.course_code === course,
          ),
        ],
      });
    }
  }

  const value = (cell?: Cell) =>
    (measure === "hours" ? cell?.hours : cell?.due.length) ?? 0;

  const courses = [...titles.keys()]
    .sort()
    .filter((course) =>
      columns.some((column) =>
        value(cells.get(course + "|" + column)),
      ),
    );

  const max = Math.max(...[...cells.values()].map(value), 0);

  const first = courses.length
    ? courses[0] + "|" + columns[0]
    : "";

  if (!courses.length) return null;

  return (
    <>
      <table className="heat-table" onKeyDown={moveFocus}>
        <thead>
          <tr>
            <th scope="col">Course</th>

            {columns.map((column) => (
              <th
                key={column}
                scope="col"
                aria-current={
                  column === columnOf(today) ? "date" : undefined
                }
              >
                {byMonth
                  ? formatDate(column + "-01", {
                      month: "short",
                    })
                  : formatDate(column, {
                      weekday: "short",
                      day: "numeric",
                    })}
              </th>
            ))}
          </tr>
        </thead>

        <tbody>
          {courses.map((course) => (
            <tr key={course}>
              <th scope="row" title={titles.get(course)}>
                {course}
              </th>

              {columns.map((column) => {
                const id = course + "|" + column;

                const cell = cells.get(id) ?? {
                  id,
                  name:
                    course +
                    ", " +
                    (byMonth
                      ? formatDate(column + "-01", {
                          month: "long",
                        })
                      : formatDate(column)),
                  hours: 0,
                  due: [],
                };

                return (
                  <td key={column}>
                    <HeatCell
                      cell={cell}
                      value={value(cell)}
                      max={max}
                      tabbable={id === (active?.id ?? first)}
                      current={column === columnOf(today)}
                      onActive={onActive}
                    />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>

      <Scale max={max} measure={measure} />
    </>
  );
}

function MonthGrid({
  days,
  measure,
  today,
  active,
  onActive,
}: GridProps) {
  const due = useDue();

  const cells: Cell[] = days.map((day) => ({
    id: day.date,
    name: formatDate(day.date),
    hours: day.hours,
    due: due(day),
    day,
  }));

  const value = (cell: Cell) =>
    measure === "hours" ? cell.hours : cell.due.length;

  const max = Math.max(...cells.map(value), 0);

  const padded: (Cell | null)[] = [
    ...Array<null>(
      (new Date(days[0].date).getUTCDay() + 6) % 7,
    ).fill(null),
    ...cells,
  ];

  const weeks = Array.from(
    { length: Math.ceil(padded.length / 7) },
    (_, i) => padded.slice(i * 7, i * 7 + 7),
  );

  return (
    <>
      <table className="heat-table month" onKeyDown={moveFocus}>
        <thead>
          <tr>
            {WEEKDAYS.map((name) => (
              <th key={name} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>

        <tbody>
          {weeks.map((week, i) => (
            <tr key={i}>
              {week.map((cell, j) => (
                <td key={j}>
                  {cell && (
                    <HeatCell
                      cell={cell}
                      value={value(cell)}
                      max={max}
                      tabbable={
                        cell.id === (active?.id ?? cells[0].id)
                      }
                      current={cell.id === today}
                      caption={String(Number(cell.id.slice(8)))}
                      onActive={onActive}
                    />
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>

      <Scale max={max} measure={measure} />
    </>
  );
}

function Scale({
  max,
  measure,
}: {
  max: number;
  measure: Measure;
}) {
  if (!max) return null;

  return (
    <p className="scale muted">
      0
      {[1, 2, 3, 4, 5].map((step) => (
        <i key={step} className="heat" data-step={step} />
      ))}
      {plural(
        round(max),
        measure === "hours" ? "hour" : "deadline",
      )}
    </p>
  );
}

function Details({ cell }: { cell: Cell | null }) {
  const { dateTime } = useZone();

  return (
    <div className="details" aria-live="polite">
      {!cell ? (
        <p className="muted">
          Point at a square, or use the arrow keys, to see its
          deadlines.
        </p>
      ) : (
        <>
          <b>
            {cell.name} · {plural(round(cell.hours), "hour")}
            {cell.day && ` · ${cell.day.level} load`}
          </b>

          {cell.due.length ? (
            <ul>
              {cell.due.map((task) => (
                <li key={task.id}>
                  {task.course_code}: {task.title}{" "}
                  <span className="muted">
                    due {dateTime(task.due_at)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">Nothing due.</p>
          )}
        </>
      )}
    </div>
  );
}

function DeadlineSummary({ days }: { days: Day[] }) {
  const due = useDue();

  const conflicts = days
    .map((day) => ({
      date: day.date,
      courses: [
        ...new Set(due(day).map((task) => task.course_code)),
      ],
    }))
    .filter(({ courses }) => courses.length > 1);

  const totals = WEEKDAYS.map((name, i) => ({
    name,
    count: days
      .filter(
        (day) => (new Date(day.date).getUTCDay() + 6) % 7 === i,
      )
      .reduce((n, day) => n + due(day).length, 0),
  }));

  const max = Math.max(...totals.map(({ count }) => count));

  return (
    <div className="split">
      <div>
        <h3>Conflict pairs</h3>

        {conflicts.length ? (
          <ul className="scroll-list">
            {conflicts.map(({ date, courses }) => (
              <li key={date}>
                <b>{formatDate(date)}</b>{" "}
                {courses.map((course) => (
                  <span key={course} className="chip">
                    {course}
                  </span>
                ))}
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">
            No day has deadlines from two or more courses.
          </p>
        )}
      </div>

      <div>
        <h3>Deadlines per weekday</h3>

        <ul className="bars">
          {totals.map(({ name, count }) => (
            <li key={name}>
              <b>{count}</b>

              <i style={{ height: (count / max) * 90 + "px" }} />

              {name}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
