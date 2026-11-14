// Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)

// ============================================================
// A provider sign-in (Google, Apple) that has no account yet: the signed signup token and the
// verified email wait here, for this tab only, while the person finishes the sign-up form.
// sessionStorage: gone when the tab closes, never sent anywhere except with the sign-up request.
// ============================================================

export interface PendingSsoSignup {
  provider: string;
  token: string;
  email: string;
  name: string;
  at: number;
}

const KEY = "workloadhub-sso-signup";
const MAX_AGE_MS = 20 * 60_000; // the server's token lifetime

export const PROVIDER_NAMES: Record<string, string> = { google: "Google", apple: "Apple", simulated: "Simulated SSO" };

export function savePendingSsoSignup(p: Omit<PendingSsoSignup, "at">): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ ...p, at: Date.now() }));
  } catch {
    /* storage unavailable: the sign-up page will ask them to start again */
  }
}

export function readPendingSsoSignup(): PendingSsoSignup | null {
  try {
    const p = JSON.parse(sessionStorage.getItem(KEY) ?? "null") as PendingSsoSignup | null;
    if (!p || typeof p.token !== "string" || typeof p.email !== "string" || Date.now() - p.at > MAX_AGE_MS) return null;
    return p;
  } catch {
    return null;
  }
}

export function clearPendingSsoSignup(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    /* nothing to clear */
  }
}
