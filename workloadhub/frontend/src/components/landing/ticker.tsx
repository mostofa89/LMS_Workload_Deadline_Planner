"use client";

// Landing page — section 3: the scrolling learning-cycle ticker.
// The track repeats its group until it is at least twice the viewport wide, keeping an even count so the
// -50% loop is seamless; the copies are hidden from screen readers.

import { Fragment, useEffect, useRef, useState, type CSSProperties } from "react";

const STEPS = ["Discover", "Learn", "Practice", "Apply", "Reflect", "Grow"];

function TickGroup({ hidden }: { hidden: boolean }) {
  return (
    <div className="tick-group" aria-hidden={hidden || undefined}>
      {STEPS.map((step, i) => (
        <Fragment key={step}>
          <span className="tick">
            <b>{String(i + 1).padStart(2, "0")}</b>
            {step}
          </span>
          <span className="tick-sep" aria-hidden="true" />
        </Fragment>
      ))}
    </div>
  );
}

export function Ticker() {
  const trackRef = useRef<HTMLDivElement>(null);
  const [groups, setGroups] = useState(2);

  useEffect(() => {
    const fill = () => {
      const first = trackRef.current?.querySelector(".tick-group");
      const width = first?.getBoundingClientRect().width ?? 0;
      if (!width) return;
      const half = Math.max(1, Math.ceil(window.innerWidth / width));
      setGroups((n) => Math.max(n, half * 2));
    };
    fill();
    let timer: number | undefined;
    const onResize = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(fill, 200);
    };
    window.addEventListener("resize", onResize, { passive: true });
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("resize", onResize);
    };
  }, []);

  return (
    <div
      className="ticker"
      role="region"
      aria-label="The WorkloadHub learning cycle: Discover, Learn, Practice, Apply, Reflect, Grow"
    >
      <div
        ref={trackRef}
        className="ticker-track"
        style={{ "--ticker-dur": `${(30 * groups) / 2}s` } as CSSProperties}
      >
        {Array.from({ length: groups }, (_, i) => (
          <TickGroup key={i} hidden={i > 0} />
        ))}
      </div>
    </div>
  );
}
