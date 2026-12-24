// Landing page — shared: progress-bar fill. Starts empty and grows to `value`% when scrolled into view
// (animated by landing-effects.tsx); without JavaScript it renders at full width straight away.

import type { CSSProperties } from "react";

export function MeterFill({ value }: { value: number }) {
  return <span className="meter-fill" data-fill={value} style={{ "--fill": `${value}%` } as CSSProperties} />;
}
