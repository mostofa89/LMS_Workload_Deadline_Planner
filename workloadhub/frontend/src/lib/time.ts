// Shared — used by several features (not tied to one of F1–F25)

// ============================================================
// WorkloadHub — client date helpers (pure functions, no data)
// ============================================================

export function iso(daysFromNow: number, hour = 12, minute = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + daysFromNow);
  d.setHours(hour, minute, 0, 0);
  return d.toISOString();
}

export function daysAgo(days: number, hour = 12, minute = 0): string {
  return iso(-days, hour, minute);
}
