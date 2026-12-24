// Shared — used by several features (not tied to one of F1–F25)

// Shared colour scale for every heatmap: five blue steps defined as theme tokens in globals.css
// (--heat-0 … --heat-4, with a matching text colour each), so light and dark mode both read correctly.

export const HEAT_LEVELS = 5;

/** Step 0-4 for a value relative to the largest value shown. Zero is always the palest step. */
export function heatStep(value: number, max: number): number {
  if (value <= 0 || max <= 0) return 0;
  return Math.min(HEAT_LEVELS - 1, Math.max(1, Math.ceil((value / max) * (HEAT_LEVELS - 1))));
}

export const heatFill = (step: number): string => `var(--heat-${step})`;
export const heatText = (step: number): string => `var(--heat-ink-${step})`;
