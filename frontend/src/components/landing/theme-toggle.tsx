"use client";

// Landing page — shared: light/dark switch. Uses the same `workloadhub-theme` preference as the app
// (lib/theme.ts), so a choice made here carries over to the signed-in screens and back.

import { useEffect, useState } from "react";
import { applyTheme, currentTheme, savedTheme, THEME_KEY } from "@/lib/theme";

export function ThemeToggle() {
  const [dark, setDark] = useState(false);

  useEffect(() => {
    const root = document.documentElement;
    const sync = () => setDark(currentTheme() === "dark");
    sync();

    // Every toggle on the page (desktop + mobile menu) follows the <html> class, whoever changed it.
    const observer = new MutationObserver(sync);
    observer.observe(root, { attributes: true, attributeFilter: ["class"] });

    // No saved choice: follow the operating system live.
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    const onScheme = () => {
      if (!savedTheme() && mq) applyTheme(mq.matches ? "dark" : "light", false);
    };
    mq?.addEventListener?.("change", onScheme);

    // Another tab changed the preference.
    const onStorage = (e: StorageEvent) => {
      if (e.key !== THEME_KEY) return;
      if (e.newValue === "dark" || e.newValue === "light") applyTheme(e.newValue, false);
      else onScheme();
    };
    window.addEventListener("storage", onStorage);

    return () => {
      observer.disconnect();
      mq?.removeEventListener?.("change", onScheme);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  return (
    <button
      className="theme-toggle"
      type="button"
      aria-pressed={dark}
      aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
      onClick={() => applyTheme(currentTheme() === "dark" ? "light" : "dark")}
    >
      <span className="tt-track" aria-hidden="true">
        <span className="tt-knob" />
      </span>
      <span className="tt-label" aria-hidden="true">
        {dark ? "Light" : "Dark"}
      </span>
    </button>
  );
}
