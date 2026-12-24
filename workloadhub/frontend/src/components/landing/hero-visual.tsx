// Landing page — hero product preview: one week of a student's workload as the app shows it (course x day
// heatmap of estimated study hours, deadline markers, the week's level), with two things the app raises on
// top of it: a deadline clash warning and a suggested study block. Sample data from the demo courses.

import type { CSSProperties } from "react";
import { CalendarClock, GraduationCap, TriangleAlert } from "lucide-react";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const TODAY = 1; // Tuesday

// hours of estimated study per day; `due` is the day index of a deadline in that course this week
const ROWS: { code: string; hours: number[]; due?: number }[] = [
  { code: "CSE470", hours: [1, 1.5, 2, 2.5, 0.5, 0, 0], due: 3 },
  { code: "CSE422", hours: [0.5, 1, 1.5, 2, 2, 0, 0], due: 4 },
  { code: "CSE370", hours: [0, 0, 1, 1, 1.5, 1, 0], due: 5 },
  { code: "CSE331", hours: [1, 0.5, 0, 0, 0, 0, 0] },
  { code: "EEE101", hours: [0.5, 0.5, 0.5, 0, 0, 0, 0] },
];
const TOTAL = ROWS.reduce((sum, r) => sum + r.hours.reduce((a, b) => a + b, 0), 0);
const AVAILABLE = 30;

const level = (h: number) => (h === 0 ? 0 : h <= 0.5 ? 1 : h <= 1 ? 2 : h <= 2 ? 3 : 4);

export function HeroVisual() {
  let cell = 0;
  return (
    <div
      className="hv"
      data-hero="4"
      role="img"
      aria-label={`Preview of the weekly workload screen: about ${TOTAL} hours of estimated study this week out of ${AVAILABLE} available, the heaviest day is Thursday, a warning that two major deadlines fall within 24 hours, and a suggested study block on Tuesday afternoon.`}
    >
      <div className="hv-stage">
        <div className="hv-window">
          <div className="hv-bar">
            <span className="hv-logo"><GraduationCap strokeWidth={2.3} /></span>
            <span className="hv-title">Weekly workload</span>
            <span className="hv-week">16 – 22 Nov</span>
            <span className="hv-seg"><b>Week</b><i>Month</i></span>
          </div>

          <div className="hv-body">
            <div className="hv-summary">
              <div>
                <span className="hv-k">Estimated this week</span>
                <span className="hv-big">{TOTAL} h <small>of {AVAILABLE} h available</small></span>
              </div>
              <span className="hv-level">Moderate</span>
            </div>
            <div className="hv-meter"><span style={{ width: `${(TOTAL / AVAILABLE) * 100}%` }} /></div>

            <div className="hv-heat">
              <span />
              {DAYS.map((d, i) => (
                <span key={d} className={i === TODAY ? "hv-day today" : "hv-day"}>{d}</span>
              ))}
              {ROWS.map((r) => (
                <div className="hv-row" key={r.code}>
                  <span className="hv-code">{r.code}</span>
                  {r.hours.map((h, i) => (
                    <span
                      key={i}
                      className={`hv-cell l${level(h)}${r.due === i ? " due" : ""}`}
                      style={{ "--i": cell++ } as CSSProperties}
                    />
                  ))}
                </div>
              ))}
            </div>

            <div className="hv-legend">
              <span><i className="l1" />Light</span>
              <span><i className="l2" />Moderate</span>
              <span><i className="l3" />Heavy</span>
              <span><i className="l4" />Overloaded</span>
              <span><i className="due-key" />Deadline</span>
            </div>
          </div>
        </div>

        <div className="hv-card hv-clash">
          <span className="hv-card-icon warn"><TriangleAlert /></span>
          <div>
            <p className="hv-card-k">Possible clash</p>
            <p className="hv-card-t">CSE470 and CSE422 are due within 24 hours</p>
            <p className="hv-card-s">Due Thu and Fri · both major</p>
          </div>
        </div>

        <div className="hv-card hv-plan">
          <span className="hv-card-icon"><CalendarClock /></span>
          <div>
            <p className="hv-card-k">Suggested study block</p>
            <p className="hv-card-t">Tue 14:00 – 15:30</p>
            <p className="hv-card-s">Use-case diagrams · CSE470</p>
            <div className="hv-card-actions"><span className="hv-accept">Accept</span><span className="hv-move">Move</span></div>
          </div>
        </div>
      </div>
    </div>
  );
}
