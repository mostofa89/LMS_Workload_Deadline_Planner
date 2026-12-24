"use client";

// Landing page — shared: scroll effects for the whole page (renders nothing).
//  - turns on smooth anchor scrolling while the landing page is mounted;
//  - staggers the reveal of cards inside every [data-stagger] group;
//  - fades .reveal blocks in, counts [data-count] numbers up and grows .meter-fill bars as they scroll into view.
// Without JavaScript (or with reduced motion) everything simply shows in its final state.

import { useEffect } from "react";

function formatCount(el: HTMLElement, value: number): string {
  const decimals = parseInt(el.dataset.decimals ?? "0", 10);
  return decimals > 0 ? value.toFixed(decimals) : Math.round(value).toLocaleString("en-US");
}

function runCounter(el: HTMLElement, reduced: boolean) {
  const target = parseFloat(el.dataset.count ?? "");
  if (Number.isNaN(target)) return;
  if (reduced) {
    el.textContent = formatCount(el, target);
    return;
  }
  let start: number | null = null;
  const duration = 1400;
  const step = (ts: number) => {
    if (start === null) start = ts;
    const t = Math.min(1, (ts - start) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    el.textContent = formatCount(el, t < 1 ? target * eased : target);
    if (t < 1) window.requestAnimationFrame(step);
  };
  window.requestAnimationFrame(step);
}

/** Observe each element once; `onEnter` runs the first time it is visible. */
function onceVisible(els: HTMLElement[], threshold: number, onEnter: (el: HTMLElement) => void, rootMargin?: string) {
  const io = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          io.unobserve(entry.target);
          onEnter(entry.target as HTMLElement);
        }
      }
    },
    { threshold, rootMargin },
  );
  els.forEach((el) => io.observe(el));
  return io;
}

export function LandingEffects({ rootId }: { rootId: string }) {
  useEffect(() => {
    const root = document.getElementById(rootId);
    if (!root) return;
    const html = document.documentElement;
    html.classList.add("landing-smooth");
    root.classList.add("js");

    const reduced = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const animate = "IntersectionObserver" in window && !reduced;
    const all = <T extends HTMLElement>(sel: string) => Array.from(root.querySelectorAll<T>(sel));

    // Stagger delays
    all("[data-stagger]").forEach((wrap) => {
      Array.from(wrap.querySelectorAll<HTMLElement>(":scope > .reveal")).forEach((el, i) => {
        el.style.setProperty("--d", `${Math.min(i * 70, 420)}ms`);
      });
    });

    const observers: IntersectionObserver[] = [];
    const reveals = all(".reveal");
    const counters = all("[data-count]");
    const meters = all(".meter-fill[data-fill]");
    const fillMeter = (el: HTMLElement) => {
      el.style.width = `${el.dataset.fill}%`;
    };

    if (!animate) {
      reveals.forEach((el) => el.classList.add("in"));
      counters.forEach((el) => (el.textContent = formatCount(el, parseFloat(el.dataset.count ?? "0"))));
      meters.forEach(fillMeter);
    } else {
      observers.push(onceVisible(reveals, 0.15, (el) => el.classList.add("in"), "0px 0px -40px 0px"));
      counters.forEach((el) => (el.textContent = formatCount(el, 0)));
      observers.push(onceVisible(counters, 0.5, (el) => runCounter(el, reduced)));
      observers.push(onceVisible(meters, 0.4, fillMeter));
    }

    return () => {
      observers.forEach((io) => io.disconnect());
      html.classList.remove("landing-smooth");
    };
  }, [rootId]);

  return null;
}
