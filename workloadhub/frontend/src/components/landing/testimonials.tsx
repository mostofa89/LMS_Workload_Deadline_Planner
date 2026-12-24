// Landing page — section 8: creator testimonials.

import { SectionHead } from "./section-head";

const QUOTES = [
  {
    quote:
      "WorkloadHub is the first tool that tells me the week before things burn. Four cohorts run calmer than one used to.",
    initials: "MC",
    avatar: "",
    name: "Maya Chen",
    role: "Design educator · 4 cohorts",
  },
  {
    quote: "We cut launch prep from three weeks to six days. The deadline radar alone pays for the subscription.",
    initials: "AO",
    avatar: "a2",
    name: "Andre Okafor",
    role: "Founder, PixelPath Bootcamp",
  },
  {
    quote: "It is the calmest dashboard I own. Students feel it too — completion is up 22% since we switched.",
    initials: "SM",
    avatar: "a3",
    name: "Sofia Marino",
    role: "Writing coach · 12k students",
  },
];

export function Testimonials() {
  return (
    <section className="section" id="stories" aria-labelledby="stories-title">
      <div className="lp-container">
        <SectionHead
          eyebrow="Loved by creators"
          titleId="stories-title"
          title="Course creators ship calmer with WorkloadHub"
          lede="From solo educators to bootcamp teams, thousands plan lessons and launch cohorts here every week."
        />
        <div className="quote-grid" data-stagger>
          {QUOTES.map((q) => (
            <figure key={q.name} className="card quote reveal">
              <blockquote>
                <p>{q.quote}</p>
              </blockquote>
              <figcaption>
                <span className={`avatar${q.avatar ? ` ${q.avatar}` : ""}`} aria-hidden="true">
                  {q.initials}
                </span>
                <span>
                  <span className="q-name">{q.name}</span>
                  <span className="q-role">{q.role}</span>
                </span>
              </figcaption>
            </figure>
          ))}
        </div>
      </div>
    </section>
  );
}
