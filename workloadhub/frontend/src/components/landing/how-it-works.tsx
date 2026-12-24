// Landing page — section 7: "How it works" in three steps.

import { SectionHead } from "./section-head";

const STEPS = [
  {
    title: "Map your curriculum",
    text: "Import your outline, break it into lessons and stages, and set target dates — in one afternoon, not a lost week.",
  },
  {
    title: "Watch the workload",
    text: "Every lesson, student, and deadline lives on one board. Bottlenecks surface early, while they are still cheap to fix.",
  },
  {
    title: "Launch and grow",
    text: "Ship cohort after cohort with reminders, launch runways, and retros that make each launch smoother than the last.",
  },
];

export function HowItWorks() {
  return (
    <section className="section alt" id="how" aria-labelledby="how-title">
      <div className="lp-container">
        <SectionHead
          eyebrow="How it works"
          titleId="how-title"
          title="From course chaos to launch day in three steps"
          lede="No migration weekend, no new habit to force. Set up in an afternoon and let the workspace carry the load."
        />
        <ol className="steps" data-stagger>
          <li className="steps-line" aria-hidden="true" />
          {STEPS.map((s, i) => (
            <li key={s.title} className="step reveal">
              <span className="step-num" aria-hidden="true">
                {String(i + 1).padStart(2, "0")}
              </span>
              <h3>
                <span className="sr-only">Step {i + 1}: </span>
                {s.title}
              </h3>
              <p>{s.text}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
