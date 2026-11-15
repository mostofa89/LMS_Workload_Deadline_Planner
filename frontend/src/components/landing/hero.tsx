// Landing page — section 2: hero. Left: announcement, headline, description, calls to action and plain facts
// (no invented numbers). Right: a product preview built from what the app really does: the weekly workload
// heatmap (F12), a deadline clash warning (F13) and a suggested study block (F14), on a dark keylight stage.
// Server component: CSS-only motion, reduced-motion aware (landing.css, "Hero").

import { ArrowRight, Building2, Fingerprint, ShieldCheck } from "lucide-react";
import { HeroVisual } from "./hero-visual";

const PROOF = [
  { Icon: Fingerprint, text: "Passkey and two-step sign-in" },
  { Icon: ShieldCheck, text: "Role-based access for 11 roles" },
  { Icon: Building2, text: "Your data stays with your institution" },
];

export function Hero() {
  return (
    <section className="hero" id="top" aria-labelledby="hero-title">
      <div className="hero-atmos" aria-hidden="true">
        <span className="hero-bloom" />
        <span className="hero-drift" />
        <span className="hero-lines" />
      </div>

      <div className="lp-container hero-grid">
        <div className="hero-copy">
          <a className="hero-badge" href="/login" data-hero="1">
            <span className="hero-badge-tag">New</span>
            <span>Sign in with a passkey</span>
            <ArrowRight className="hero-badge-arrow" aria-hidden="true" />
          </a>

          <h1 id="hero-title" data-hero="2">
            <span className="hero-line">See every deadline.</span>{" "}
            <span className="hero-line accent">Balance every week.</span>
          </h1>

          <p className="hero-sub" data-hero="3">
            WorkloadHub puts every course&apos;s assessments on one calendar, shows each student their real weekly
            load, flags deadline clashes before staff publish, and helps advisors reach students early.
          </p>

          <div className="hero-ctas" data-hero="4">
            <a className="btn btn-primary btn-lg" href="/register">
              Get started <ArrowRight className="btn-arrow" aria-hidden="true" />
            </a>
            <a className="btn btn-quiet btn-lg" href="#features">
              Explore features
            </a>
          </div>

          <ul className="hero-proof" data-hero="5" aria-label="Security and access">
            {PROOF.map(({ Icon, text }) => (
              <li key={text}>
                <Icon aria-hidden="true" />
                {text}
              </li>
            ))}
          </ul>
        </div>

        <HeroVisual />
      </div>
    </section>
  );
}
