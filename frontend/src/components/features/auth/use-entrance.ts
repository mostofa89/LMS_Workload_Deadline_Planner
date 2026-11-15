"use client";

// Feature F1 / FR-01 — the sign-in screens' entrance: one master timeline, played once per page load, built on
// the Web Animations API (no dependency). Every tween resolves to the authored style and is cancelled when the
// whole timeline has finished, leaving the page static.
//
//   RISE      headlines rise line by line out of masks
//   SETTLE    supporting copy and form rows: a short rise with opacity
//   LIFT      glass cards: rise + scale .985 -> 1
//   DRAW      hairline rules grow outward from the label they frame
//   PRESENCE  quiet details: opacity only
//
// Eye path: brand mark -> statement -> greeting -> form, top to bottom (cards lift in beneath) -> quiet details.

import { useEffect, useState, type RefObject } from "react";
import s from "./auth-shell.module.css";

const EXPO = "cubic-bezier(.16,1,.3,1)";
const QUINT = "cubic-bezier(.22,1,.36,1)";
const DRAW = "cubic-bezier(.65,0,.35,1)";
const SOFT = "cubic-bezier(.33,1,.68,1)";

const sel = (cls: string) => "." + CSS.escape(cls);

/** Returns whether the pre-roll (hidden) state is still on. */
export function useEntrance(rootRef: RefObject<HTMLElement | null>): boolean {
  const [entering, setEntering] = useState(true);

  useEffect(() => {
    const root = rootRef.current;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (!root || reduced || typeof root.animate !== "function") {
      setEntering(false);
      return;
    }
    const anims: Animation[] = [];
    let cancelled = false;

    const run = () => {
      if (cancelled) return;
      const $ = (cls: string) => root.querySelector<HTMLElement>(sel(cls));
      const $$ = (q: string) => [...root.querySelectorAll<HTMLElement>(q)];
      const W = innerWidth, H = innerHeight;

      // one design pixel at the current scale (--u), and a calmer distance on phones
      const probe = document.createElement("div");
      probe.style.cssText = "position:absolute;visibility:hidden;width:calc(100 * var(--u))";
      root.appendChild(probe);
      const u = probe.getBoundingClientRect().width / 100 || 1;
      probe.remove();
      const k = matchMedia("(max-width:739.98px)").matches ? 0.75 : 1;
      const d = (px: number) => +(px * u * k).toFixed(2);

      const inView = (el: Element | null): el is HTMLElement => {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        return r.height > 0 && r.bottom > 0 && r.top < H && r.right > 0 && r.left < W;
      };
      const play = (el: Element, frames: Keyframe[], delay: number, duration: number, easing: string, pseudoElement?: string) => {
        const opts: KeyframeAnimationOptions = { delay, duration, easing, fill: "both" };
        if (pseudoElement) opts.pseudoElement = pseudoElement;
        anims.push(el.animate(frames, opts));
      };

      const RISE = (el: HTMLElement | null, t: number, dur = 950, stagger = 90) => {
        if (!inView(el)) return;
        const words = [...el.querySelectorAll<HTMLElement>("[data-rise-word]")];
        if (!words.length) return SETTLE(el, t, 10, dur);
        let top: number | null = null, line = -1;
        for (const w of words) {
          if (w.offsetTop !== top) { top = w.offsetTop; line++; }
          play(w.firstElementChild ?? w, [{ transform: "translateY(125%)" }, { transform: "none" }], t + line * stagger, dur, EXPO);
        }
      };
      const SETTLE = (el: HTMLElement | null, t: number, y = 10, dur = 640, scale?: number) => {
        if (!inView(el)) return;
        const from = `translate3d(0,${d(y)}px,0)` + (scale ? ` scale(${scale})` : "");
        play(el, [{ opacity: 0, transform: from }, { opacity: 1, transform: "none" }], t, dur, QUINT);
      };
      const LIFT = (el: HTMLElement, t: number) => {
        if (!inView(el)) return;
        play(el, [{ opacity: 0, transform: `translate3d(0,${d(28)}px,0) scale(.985)` }, { opacity: 1, transform: "none" }], t, 1050, EXPO);
      };
      const DRAWN = (el: HTMLElement | null, pseudo: string, t: number, origin: string) => {
        if (!inView(el)) return;
        const base = getComputedStyle(el, pseudo).transform;
        const b = base && base !== "none" ? base + " " : "";
        play(el, [
          { opacity: 1, transformOrigin: origin, transform: b + "scaleX(0)" },
          { opacity: 1, transformOrigin: origin, transform: b + "scaleX(1)" },
        ], t, 760, DRAW, pseudo);
      };
      const PRESENCE = (el: HTMLElement | null, t: number, dur = 520) => {
        if (!inView(el)) return;
        play(el, [{ opacity: 0 }, { opacity: 1 }], t, dur, SOFT);
      };

      // 01  brand signature: the mark settles, the wordmark is unveiled from it
      SETTLE($(s.logoMark), 0, 0, 760, 0.86);
      const word = $(s.logoWord);
      if (inView(word))
        play(word, [
          { opacity: 1, clipPath: "inset(-30% 100% -30% 0)", transform: `translate3d(${-d(8)}px,0,0)` },
          { opacity: 1, clipPath: "inset(-30% -6% -30% 0)", transform: "none" },
        ], 90, 860, EXPO);
      // 02  the statement: the loudest type on the page rises first
      RISE($(s.heroTitle), 160);
      // 03  the greeting answers it on the right, same vocabulary, quieter
      RISE($(s.panelTitle), 320, 860);
      SETTLE($(s.panelSub), 430, 8, 600);
      // 04  supporting copy under the statement
      SETTLE($(s.heroCopy), 470, 12, 720);
      // 05  the form resolves top to bottom; the main action lands with a hair of scale
      $$(`${sel(s.body)} > *`).forEach((el, i) => {
        const big = el.matches(`${sel(s.passkeySlot)}, ${sel(s.ctaSlot)}`);
        SETTLE(el, 500 + i * 70, 10, big ? 680 : 620, big ? 0.985 : undefined);
      });
      // 06  glass cards lift in underneath, in reading order (left -> right)
      $$(sel(s.card)).filter(inView)
        .sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)
        .forEach((c, i) => LIFT(c, 620 + i * 90));
      // 07  quiet details close the composition
      const rule = $(s.trustRule);
      DRAWN(rule, "::before", 1000, "right center");
      DRAWN(rule, "::after", 1000, "left center");
      PRESENCE($(s.trustLabel), 1060);
      $$(sel(s.marksRow)).forEach((el, i) => PRESENCE(el, 1140 + i * 80, 600));
      $$(`${sel(s.authFoot)} a`).forEach((el, i) => PRESENCE(el, 1160 + i * 40, 480));
      PRESENCE($(s.legal), 1280, 520);

      // the first frame already carries every pre-roll state (fill: both), so lift the CSS veil now
      setEntering(false);
      // stillness: cancel every tween (each ends on the authored style)
      Promise.all(anims.map((a) => a.finished)).then(() => anims.forEach((a) => a.cancel()), () => undefined);
    };

    // wait for the fonts (max 400ms) so the line grouping matches the final wrapping
    Promise.race([document.fonts?.ready, new Promise((r) => setTimeout(r, 400))]).then(() => requestAnimationFrame(run));
    return () => {
      cancelled = true;
      anims.forEach((a) => a.cancel());
    };
  }, [rootRef]);

  return entering;
}
