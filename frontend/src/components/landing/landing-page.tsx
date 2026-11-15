// Landing page — the public home page at "/", assembled from one component per section:
//
//   1  navbar.tsx         sticky header, mobile menu, theme toggle, session-aware sign-in link
//   2  hero.tsx           announcement, headline, calls to action, plain facts; hero-visual.tsx: product preview
//   3  ticker.tsx         scrolling learning-cycle strip
//   4  metrics.tsx        headline numbers
//   5  features.tsx       six feature cards
//   6  workload.tsx       sample course workload cards
//   7  how-it-works.tsx   three steps
//   8  testimonials.tsx   creator quotes
//   9  pricing.tsx        pricing tiers
//   10 faq.tsx            FAQ accordion
//   11 cta.tsx            final call to action
//   12 footer.tsx         site footer
//   13 back-to-top.tsx    floating back-to-top button
//
// Shared pieces: brand.tsx (ink tile + wordmark), section-head.tsx, meter-fill.tsx, theme-toggle.tsx, landing-effects.tsx, landing.css.
// The landing page is marketing content, not one of the F1–F25 features.

import "./landing.css";
import { BackToTop } from "./back-to-top";
import { Cta } from "./cta";
import { Faq } from "./faq";
import { Features } from "./features";
import { Footer } from "./footer";
import { Hero } from "./hero";
import { HowItWorks } from "./how-it-works";
import { LandingEffects } from "./landing-effects";
import { Metrics } from "./metrics";
import { Navbar } from "./navbar";
import { Pricing } from "./pricing";
import { Testimonials } from "./testimonials";
import { Ticker } from "./ticker";
import { Workload } from "./workload";

const ROOT_ID = "landing";

export function LandingPage() {
  return (
    <div className="landing" id={ROOT_ID}>
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      <Navbar />
      <main id="main" tabIndex={-1}>
        <Hero />
        <Ticker />
        <Metrics />
        <Features />
        <Workload />
        <HowItWorks />
        <Testimonials />
        <Pricing />
        <Faq />
        <Cta />
      </main>
      <Footer />
      <BackToTop />
      <LandingEffects rootId={ROOT_ID} />
    </div>
  );
}
