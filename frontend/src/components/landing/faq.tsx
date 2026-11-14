"use client";

// Landing page — section 10: FAQ accordion (each question opens independently).

import { useState } from "react";
import { SectionHead } from "./section-head";

const FAQS = [
  {
    q: "How is WorkloadHub different from a generic project manager?",
    a: "Generic boards treat every task the same. WorkloadHub is built around course operations — lessons with stages, cohorts with progress, and deadlines tied to launches — so the workspace already speaks your language from day one.",
  },
  {
    q: "Can I import my existing course outline?",
    a: "Yes. Paste an outline, upload a CSV, or connect your docs, and WorkloadHub maps lessons into a pipeline you can rearrange. Most creators are fully set up in under an hour.",
  },
  {
    q: "How do student seats work?",
    a: "Students are always free. You only pay for workspace seats — you and any collaborators — so your pricing scales with your team, never with your audience.",
  },
  {
    q: "Does WorkloadHub replace my LMS?",
    a: "It works alongside whatever hosts your videos. Keep your content where it lives; WorkloadHub becomes the control room for planning, students, deadlines, and launches.",
  },
  {
    q: "Is there a free trial?",
    a: "Every plan starts with a 14-day free trial — no credit card required. Import a real course, invite real students, and see real progress before you decide.",
  },
  {
    q: "Can I cancel or export my data?",
    a: "Anytime, in one click. Your lessons, students, and analytics export to clean CSV, so leaving is as easy as arriving.",
  },
];

function FaqItem({ n, q, a }: { n: number; q: string; a: string }) {
  const [open, setOpen] = useState(false);
  // `reveal` sits on a wrapper React never re-renders, so the "in" class added on scroll survives toggling.
  return (
    <div className="reveal">
      <div className={`faq-item${open ? " open" : ""}`}>
        <h3>
          <button
            className="faq-q"
            id={`faqq${n}`}
            type="button"
            aria-expanded={open}
            aria-controls={`faqa${n}`}
            onClick={() => setOpen((o) => !o)}
          >
            {q}
            <span className="faq-icon" aria-hidden="true" />
          </button>
        </h3>
        <div className="faq-a" id={`faqa${n}`} role="region" aria-labelledby={`faqq${n}`}>
          <div>
            <p>{a}</p>
          </div>
        </div>
      </div>
    </div>
  );
}

export function Faq() {
  return (
    <section className="section" id="faq" aria-labelledby="faq-title">
      <div className="lp-container">
        <SectionHead
          eyebrow="FAQ"
          titleId="faq-title"
          title="Questions, answered"
          lede="Everything you need to know before you move your courses in."
        />
        <div className="faq-list" data-stagger>
          {FAQS.map((f, i) => (
            <FaqItem key={f.q} n={i + 1} q={f.q} a={f.a} />
          ))}
        </div>
      </div>
    </section>
  );
}
