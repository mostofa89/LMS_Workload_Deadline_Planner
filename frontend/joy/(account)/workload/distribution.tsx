"use client";

import { Donut, QueryState } from "../_components/ui";

import { addDays, formatDate, mondayOf, useZone } from "../dates";

import { courseHours, round, useDays, type Day } from "./days";

// A fixed order that stays distinguishable with colour blindness; further courses become "Other".
const COLORS = [
  "#257de0",
  "#f47230",
  "#00b894",
  "#f2a600",
  "#ee7fac",
  "#008a17",
  "#6a4ce2",
];

export function DistributionCard() {
  const today = useZone().today();

  const query = useDays({
    start: addDays(mondayOf(today), -7),
    weeks: 2,
  });

  return (
    <div className="card">
      <h2>This week by course</h2>

      {query.data ? (
        <Distribution {...query.data} />
      ) : (
        <QueryState query={query} />
      )}
    </div>
  );
}

function Distribution({
  days,
  students,
}: NonNullable<ReturnType<typeof useDays>["data"]>) {
  const sum = (list: typeof days) =>
    list.reduce((n, day) => n + day.hours, 0);

  const lastWeek = sum(days.slice(0, 7));

  const week = days.slice(7);

  const total = sum(week);

  if (!total) {
    return <p className="muted">No study hours this week.</p>;
  }

  const byCourse = new Map<string, number>();

  for (const day of week) {
    for (const [course, hours] of courseHours(day, students)) {
      byCourse.set(course, (byCourse.get(course) ?? 0) + hours);
    }
  }

  const courses = [...byCourse]
    .filter(([, hours]) => hours > 0)
    .sort(([a], [b]) => a.localeCompare(b));

  const slices = courses
    .slice(0, COLORS.length)
    .map(([label, hours], i) => ({
      label,
      value: round(hours),
      color: COLORS[i],
    }));

  if (courses.length > COLORS.length) {
    slices.push({
      label: "Other",
      value: round(
        courses
          .slice(COLORS.length)
          .reduce((n, [, hours]) => n + hours, 0),
      ),
      color: "#9ca3af",
    });
  }

  const sorted = [...week].sort((a, b) => b.hours - a.hours);

  const change = Math.round(
    ((total - lastWeek) / lastWeek) * 100,
  );

  return (
    <>
      <Donut
        slices={slices}
        total={`${round(total)}h`}
        caption={students > 1 ? "per student" : "estimated"}
        unit="h"
      />

      <dl className="facts">
        <DayFact name="Busiest day" day={sorted[0]} />
        <DayFact name="Quietest day" day={sorted[6]} />

        <div>
          <dt>From last week</dt>
          <dd>
            {lastWeek
              ? `${change > 0 ? "+" : ""}${change}%`
              : "No data"}
            {lastWeek > 0 && (
              <small>{round(lastWeek)}h last week</small>
            )}
          </dd>
        </div>
      </dl>
    </>
  );
}

function DayFact({ name, day }: { name: string; day: Day }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>
        {formatDate(day.date, { weekday: "long" })}
        <small>{round(day.hours)}h</small>
      </dd>
    </div>
  );
}
