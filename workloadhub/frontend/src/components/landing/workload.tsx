// Landing page — section 6: sample course workload cards.

import { MeterFill } from "./meter-fill";
import { SectionHead } from "./section-head";

type Status = { label: string; tone: "ok" | "mut" | "warn" };

const COURSES: {
  title: string;
  status: Status;
  students: string;
  studentsNote?: string;
  deadline: string;
  deadlineNote: string;
  build: number;
  foot: string;
  updated: string;
}[] = [
  {
    title: "Brand Systems Studio",
    status: { label: "Live", tone: "ok" },
    students: "1,248",
    deadline: "Fri · Quiz 3",
    deadlineNote: "Cohort 4 · launches Nov 21",
    build: 82,
    foot: "6 lessons live · 2 in review",
    updated: "Updated 2h ago",
  },
  {
    title: "Motion Design Sprint",
    status: { label: "Drafting", tone: "mut" },
    students: "96",
    studentsNote: "waitlist",
    deadline: "Mon · Storyboard review",
    deadlineNote: "Cohort 1 · opens Jan 12",
    build: 54,
    foot: "18 lessons planned · 1 in review",
    updated: "Updated today",
  },
  {
    title: "Data Storytelling",
    status: { label: "In review", tone: "warn" },
    students: "512",
    deadline: "Thu · Peer feedback",
    deadlineNote: "Cohort 2 · launches Dec 3",
    build: 67,
    foot: "12 lessons ready · 4 in review",
    updated: "Updated 5h ago",
  },
  {
    title: "Launch Your First Cohort",
    status: { label: "Live", tone: "ok" },
    students: "2,030",
    deadline: "Wed · Pricing page copy",
    deadlineNote: "Cohort 5 · launches Nov 28",
    build: 91,
    foot: "All 24 lessons live",
    updated: "Updated 1h ago",
  },
];

export function Workload() {
  return (
    <section className="section" id="workload" aria-labelledby="workload-title">
      <div className="lp-container">
        <SectionHead
          eyebrow="Workload"
          titleId="workload-title"
          title="See every course at a glance"
          lede="Live workload cards from a real workspace — stage, students, next deadline, and build progress, always current."
        />
        <div className="work-grid" data-stagger>
          {COURSES.map((c) => (
            <article key={c.title} className="card work reveal">
              <div className="work-head">
                <h3>{c.title}</h3>
                <span className={`pill pill-${c.status.tone}`}>{c.status.label}</span>
              </div>
              <div className="work-stats">
                <div>
                  <span className="ws-k">Students</span>
                  <span className="ws-v">
                    {c.students}
                    {c.studentsNote && <small>{c.studentsNote}</small>}
                  </span>
                </div>
                <div>
                  <span className="ws-k">Next deadline</span>
                  <span className="ws-v sm">{c.deadline}</span>
                  <span className="ws-small">{c.deadlineNote}</span>
                </div>
              </div>
              <div>
                <div className="build-row">
                  <span>Course build</span>
                  <b>{c.build}%</b>
                </div>
                <div className="meter" aria-hidden="true">
                  <MeterFill value={c.build} />
                </div>
              </div>
              <div className="work-foot">
                <span>{c.foot}</span>
                <span>{c.updated}</span>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
