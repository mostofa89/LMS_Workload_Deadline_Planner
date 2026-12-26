// Landing page — section 5: the six product feature cards.

import { SectionHead } from "./section-head";

const FEATURES = [
  {
    viz: "fv-pipe",
    bars: 4,
    title: "Lesson pipeline",
    text: "Move lessons from idea to published through stages your whole team understands — drafting, review, scheduled, live.",
  },
  {
    viz: "fv-roster",
    bars: 12,
    title: "Student roster",
    text: "Every cohort and learner in one view: progress, activity, and quiet flags that tell you who needs a nudge this week.",
  },
  {
    viz: "fv-radar",
    bars: 4,
    title: "Deadline radar",
    text: "Quizzes, feedback rounds, and launch dates on a single timeline, so nothing sneaks up on your weekend again.",
  },
  {
    viz: "fv-runway",
    bars: 5,
    title: "Launch runway",
    text: "Plan pricing windows, waitlist opens, and announcement dates in one place — then watch the runway fill itself.",
  },
  {
    viz: "fv-loop",
    bars: 2,
    title: "Feedback loops",
    text: "Comments pin to the exact lesson and resolve before release, so quality ships together with the course.",
  },
  {
    viz: "fv-grow",
    bars: 5,
    title: "Growth insights",
    text: "Completion, drop-off, and revenue signals that show exactly which lesson to improve before the next cohort.",
  },
];

export function Features() {
  return (
    <section className="section alt" id="features" aria-labelledby="features-title">
      <div className="lp-container">
        <SectionHead
          eyebrow="Features"
          titleId="features-title"
          title="Everything your course business runs on"
          lede="Six quietly powerful tools that keep lessons moving, students on track, and launches boringly predictable."
        />
        <div className="feature-grid" data-stagger>
          {FEATURES.map((f, i) => {
            const num = String(i + 1).padStart(2, "0");
            return (
              <article key={f.title} className="card feature reveal">
                <span className="ghost-num" aria-hidden="true">
                  {num}
                </span>
                <span className="f-num" aria-hidden="true">
                  {num}
                </span>
                <div className={`fviz ${f.viz}`} aria-hidden="true">
                  {Array.from({ length: f.bars }, (_, j) => (
                    <i key={j} />
                  ))}
                </div>
                <h3>{f.title}</h3>
                <p>{f.text}</p>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
