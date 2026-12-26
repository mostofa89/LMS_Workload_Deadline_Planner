// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

// ============================================================
// Pure helpers for the configuration screens (Terms & holidays, notification templates, settings).
// The server validates everything again; these only give early, specific feedback.
// ============================================================

import type { TermInput } from "@/lib/api-remote";

/** Share of a term that has elapsed on `today` (0–100). Dates are ISO "YYYY-MM-DD". */
export function termProgress(start: string, end: string, today: string): number {
  const s = Date.parse(`${start}T00:00:00Z`);
  const e = Date.parse(`${end}T00:00:00Z`);
  const t = Date.parse(`${today}T00:00:00Z`);
  if (!Number.isFinite(s) || !Number.isFinite(e) || e <= s) return 0;
  if (t <= s) return 0;
  if (t >= e) return 100;
  return Math.round((100 * (t - s)) / (e - s));
}


/** First problem with a term form, or null. `creating` also requires a code. */
export function termFormError(f: TermInput, creating: boolean): string | null {
  if (creating && !f.code.trim()) return "Enter a term code, for example F27.";
  if (creating && f.code.trim().length > 20) return "The code can be at most 20 characters.";
  if (!f.name.trim()) return "Enter a term name.";
  if (f.name.trim().length > 100) return "The name can be at most 100 characters.";
  if (!f.start_date || !f.end_date) return "Choose a start and an end date.";
  if (f.end_date <= f.start_date) return "The term must end after it starts.";
  return null;
}

/** Placeholder names used as `{name}` in a template. Doubled braces are literal text. */
export function templatePlaceholders(text: string): string[] {
  const names = new Set<string>();
  const stripped = text.replace(/\{\{|\}\}/g, "");
  for (const m of stripped.matchAll(/\{([^{}]*)\}/g)) names.add(m[1]);
  return [...names];
}

/** First problem with a template field, or null. Mirrors the server's validation. */
export function templateFieldError(text: string, allowed: string[], maxLength: number, label: string): string | null {
  const t = text.trim();
  if (!t) return `The ${label} can't be empty.`;
  if (t.length > maxLength) return `The ${label} can be at most ${maxLength} characters.`;
  const stripped = t.replace(/\{\{|\}\}/g, "");
  if ((stripped.match(/\{/g) ?? []).length !== (stripped.match(/\}/g) ?? []).length) {
    return `The ${label} has an unmatched brace.`;
  }
  const bad = templatePlaceholders(t).filter((n) => !/^[A-Za-z_][A-Za-z0-9_]*$/.test(n) || !allowed.includes(n));
  if (bad.length) return `Unknown placeholder(s) in the ${label}: ${bad.map((b) => `{${b}}`).join(", ")}.`;
  return null;
}

export type SettingKind = "boolean" | "number" | "json";

/** How a setting value is edited: switch, number box, or JSON text. */
export function settingKind(value: unknown): SettingKind {
  if (typeof value === "boolean") return "boolean";
  if (typeof value === "number") return "number";
  return "json";
}

/** Parses the edited text for a setting. Returns { value } or { error }. */
export function parseSettingInput(kind: SettingKind, text: string): { value?: unknown; error?: string } {
  if (kind === "number") {
    const n = Number(text.trim());
    if (text.trim() === "" || !Number.isFinite(n)) return { error: "Enter a number." };
    return { value: n };
  }
  if (kind === "json") {
    try {
      return { value: JSON.parse(text) };
    } catch {
      return { error: "That isn't valid JSON. Check brackets, quotes and commas." };
    }
  }
  return { value: text === "true" };
}

/** ISO timestamp → value for <input type="datetime-local"> in the browser's time zone ("" for null). */
export function isoToLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** <input type="datetime-local"> value (browser time zone) → ISO timestamp with an offset (UTC "Z"). */
export function localInputToIso(local: string): string {
  return new Date(local).toISOString();
}
