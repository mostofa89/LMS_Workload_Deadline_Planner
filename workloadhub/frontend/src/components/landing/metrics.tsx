// Landing page — section 4: headline numbers. The counters count up when scrolled into view
// (landing-effects.tsx); the server-rendered text is the final value, so it reads correctly without JS.

const METRICS = [
  { count: 12400, decimals: 0, text: "12,400", suffix: "+", label: "Course creators run their work on WorkloadHub" },
  { count: 2.4, decimals: 1, text: "2.4", suffix: "M", label: "Students learning inside creator cohorts" },
  { count: 96, decimals: 0, text: "96", suffix: "%", label: "Launches shipped on or before deadline day" },
  { count: 4.9, decimals: 1, text: "4.9", suffix: "/5", label: "Average rating from paying creators" },
];

export function Metrics() {
  return (
    <section className="metrics" aria-labelledby="metrics-title">
      <div className="lp-container">
        <h2 id="metrics-title" className="sr-only">
          WorkloadHub by the numbers
        </h2>
        <div className="metric-grid" data-stagger>
          {METRICS.map((m) => (
            <article key={m.label} className="metric reveal">
              <p className="metric-num">
                <span data-count={m.count} data-decimals={m.decimals || undefined}>
                  {m.text}
                </span>
                <span className="metric-suf">{m.suffix}</span>
              </p>
              <p>{m.label}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
