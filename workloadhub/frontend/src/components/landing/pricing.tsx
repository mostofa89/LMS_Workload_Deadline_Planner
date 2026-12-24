// Landing page — section 9: pricing tiers.

import { SectionHead } from "./section-head";

const TIERS = [
  {
    id: "tier-starter",
    name: "Starter",
    desc: "For your first cohort.",
    price: "$19",
    featured: false,
    items: [
      "1 active course",
      "Up to 100 students",
      "Lesson pipeline & stages",
      "Deadline calendar",
      "Email reminders",
      "Community support",
    ],
  },
  {
    id: "tier-studio",
    name: "Studio",
    desc: "For a growing course business.",
    price: "$49",
    featured: true,
    items: [
      "Up to 5 active courses",
      "Up to 2,500 students",
      "Everything in Starter",
      "Workload board & capacity alerts",
      "Launch runway planning",
      "Student progress insights",
      "Custom domain",
    ],
  },
  {
    id: "tier-scale",
    name: "Scale",
    desc: "For teams shipping at scale.",
    price: "$129",
    featured: false,
    items: [
      "Unlimited courses & students",
      "Everything in Studio",
      "Team roles & approvals",
      "API & webhooks",
      "Advanced analytics & exports",
      "Dedicated success manager",
    ],
  },
];

export function Pricing() {
  return (
    <section className="section alt" id="pricing" aria-labelledby="pricing-title">
      <div className="lp-container">
        <SectionHead
          eyebrow="Pricing"
          titleId="pricing-title"
          title="Simple pricing that scales with your cohorts"
          lede="Start free for 14 days. Students are always free — you only pay for workspace seats."
        />
        <div className="price-grid" data-stagger>
          {TIERS.map((t) => (
            <article key={t.id} className={`card tier${t.featured ? " featured" : ""} reveal`} aria-labelledby={t.id}>
              {t.featured && <span className="badge">Most popular</span>}
              <h3 id={t.id}>{t.name}</h3>
              <p className="tier-desc">{t.desc}</p>
              <p className="price">
                <span className="amt">{t.price}</span>
                <span className="per">/month</span>
              </p>
              <ul>
                {t.items.map((item) => (
                  <li key={item}>
                    <span className="check" aria-hidden="true" />
                    {item}
                  </li>
                ))}
              </ul>
              <a className={`btn ${t.featured ? "btn-primary" : "btn-ghost"} btn-block`} href="/register">
                Start with {t.name}
              </a>
            </article>
          ))}
        </div>
        <p className="fine reveal">
          Prices in USD, billed monthly. Switch plans or cancel anytime — your content exports with you.
        </p>
      </div>
    </section>
  );
}
