// Landing page — section 2: hero (headline, calls to action and the dashboard preview window).

import { Fragment } from "react";
import { MeterFill } from "./meter-fill";

const SIDE_ITEMS = ["Overview", "Lessons", "Students", "Deadlines", "Launch"];
// Lesson strip under the module card: 3 done, 1 current, 6 to go.
const LESSONS: ("done" | "current" | "todo")[] = [
  "done", "done", "done", "current", "todo", "todo", "todo", "todo", "todo", "todo",
];

export function Hero() {
  return (
    <section className="hero" id="top" aria-labelledby="hero-title">
      <div className="hero-bg" aria-hidden="true">
        <div className="blob blob-a" />
        <div className="blob blob-b" />
      </div>
      <div className="lp-container hero-grid">
        <div className="hero-copy">
          <p className="chip-eyebrow" data-hero="1">
            <span className="pulse-dot" aria-hidden="true" />
            Built for online course creators
          </p>
          <h1 id="hero-title" data-hero="2">
            Every lesson, deadline, and launch — <span className="accent">one calm workspace.</span>
          </h1>
          <p className="hero-sub" data-hero="3">
            WorkloadHub is the LMS workspace for course creators: plan lessons, guide students, and hit every
            launch date without the Sunday-night scramble.
          </p>
          <div data-hero="4">
            <div className="hero-ctas">
              <a className="btn btn-primary" href="#pricing">
                Start teaching free <span aria-hidden="true">→</span>
              </a>
              <a className="btn btn-ghost" href="#how">
                See how it works <span aria-hidden="true">↓</span>
              </a>
            </div>
            <p className="hero-note">Free 14-day trial · No credit card · Cancel anytime</p>
          </div>
        </div>

        <div className="hero-visual" data-hero="4">
          <div className="orbit orbit-1" aria-hidden="true">
            <span className="orbit-dot" />
          </div>
          <div className="orbit orbit-2" aria-hidden="true" />

          <p className="float-chip">
            <span className="sq" aria-hidden="true" />2 lessons ready to publish
          </p>

          <div
            className="window"
            role="group"
            aria-label="Preview of the WorkloadHub dashboard for the fall cohort: the Guided practice module is 68 percent built, 3 of 5 lessons are complete, one lesson is in review, and the Cohort 4 public launch is 91 percent ready."
          >
            <div className="win-bar">
              <span className="win-dots" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              <span className="win-addr">workloadhub.app / fall-cohort</span>
              <span className="pill pill-ok">On track</span>
            </div>
            <div className="win-body">
              <ul className="win-side">
                {SIDE_ITEMS.map((item, i) => (
                  <li key={item} className={i === 0 ? "active" : undefined}>
                    {item}
                  </li>
                ))}
              </ul>
              <div className="win-main">
                <div className="mod-card">
                  <div className="mod-head">
                    <strong>Guided practice</strong>
                    <span className="chip">Module 4</span>
                  </div>
                  <p className="mod-meta">6 lessons · 42 students active this week</p>
                  <div className="meter-row">
                    <div className="meter" aria-hidden="true">
                      <MeterFill value={68} />
                    </div>
                    <span className="meter-val">68%</span>
                  </div>
                  <div className="lesson-strip" aria-hidden="true">
                    {LESSONS.map((state, i) => (
                      <Fragment key={i}>
                        <span className={`ld${state === "todo" ? "" : ` ${state}`}`} />
                        {i < LESSONS.length - 1 && <span className={`lc${i < 3 ? " on" : ""}`} />}
                      </Fragment>
                    ))}
                  </div>
                  <p className="strip-label">
                    <span>Discover → Grow</span>
                    <span>3 of 5 complete</span>
                  </p>
                </div>
                <div className="mini-row">
                  <span className="mr-t">
                    Lesson 12 <span>· Brand voice workshop</span>
                  </span>
                  <span className="pill pill-warn">In review</span>
                </div>
                <div className="mini-row">
                  <span className="mr-t">
                    Cohort 4 <span>· Public launch</span>
                  </span>
                  <span className="mini-meter" aria-hidden="true">
                    <MeterFill value={91} />
                  </span>
                  <span className="meter-val">91%</span>
                </div>
              </div>
            </div>
          </div>

          <div className="fc-row">
            <div
              className="float-card fc-1"
              role="group"
              aria-label="Next milestone: Apply, then reflect. Lesson 12, due Thursday."
            >
              <span className="lp-ring" aria-hidden="true" />
              <span>
                <span className="fc-k">Next milestone</span>
                <span className="fc-t">Apply, then reflect</span>
                <span className="fc-s">Lesson 12 · Due Thursday</span>
              </span>
            </div>
            <div className="float-card fc-2" role="group" aria-label="96 percent of deadlines met in the last 30 days.">
              <span className="fc-big">96%</span>
              <span className="fc-t">Deadlines met</span>
              <span className="fc-s">Last 30 days</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
