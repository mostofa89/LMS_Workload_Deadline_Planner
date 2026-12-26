"use client";

// Landing page — section 13: floating "back to top" button (appears after scrolling down).

import { useScrolledPast } from "@/lib/use-scrolled-past";

export function BackToTop() {
  const show = useScrolledPast(640);


  const toTop = () => {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: reduced ? "auto" : "smooth" });
    document.querySelector<HTMLElement>(".site-header .brand")?.focus({ preventScroll: true });
  };

  return (
    <button className={`to-top${show ? " show" : ""}`} type="button" aria-label="Back to top" onClick={toTop}>
      <span aria-hidden="true">↑</span>
    </button>
  );
}
