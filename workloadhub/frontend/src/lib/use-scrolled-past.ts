"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { useEffect, useState } from "react";

/** True once the page is scrolled more than `px` pixels (checked at most once per animation frame). */
export function useScrolledPast(px: number): boolean {
  const [past, setPast] = useState(false);
  useEffect(() => {
    let ticking = false;
    const update = () => {
      ticking = false;
      setPast(window.scrollY > px);
    };
    const onScroll = () => {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(update);
      }
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [px]);
  return past;
}
