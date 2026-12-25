// Shared — used by several features (not tied to one of F1–F25)

// One theme preference for the whole site: the public landing page (components/landing) and the app
// share the `workloadhub-theme` localStorage key. "dark" / "light" is an explicit choice; no value
// means "follow the operating system". The app applies it as the `.dark` class on <html>.

export type Theme = "light" | "dark";

export const THEME_KEY = "workloadhub-theme";
/** Key used by earlier versions of the app; read once and migrated to THEME_KEY. */
export const LEGACY_THEME_KEY = "workloadhub.theme";

/** Inline <head> script: applies the saved (or OS) theme before first paint, so there is no flash. */
export const THEME_BOOT_SCRIPT = `(function(){try{var d=document.documentElement,k="${THEME_KEY}",v=localStorage.getItem(k);if(v!=="dark"&&v!=="light"){var o=localStorage.getItem("${LEGACY_THEME_KEY}");if(o==="dark"||o==="light"){v=o;localStorage.setItem(k,o);}}var dark=v==="dark"||(v!=="light"&&window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches);d.classList.toggle("dark",dark);d.style.colorScheme=dark?"dark":"light";}catch(e){}})();`;

export function savedTheme(): Theme | null {
  try {
    const v = window.localStorage.getItem(THEME_KEY);
    return v === "dark" || v === "light" ? v : null;
  } catch {
    return null;
  }
}

export function currentTheme(): Theme {
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

export function applyTheme(theme: Theme, persist = true): void {
  const root = document.documentElement;
  root.classList.toggle("dark", theme === "dark");
  root.style.colorScheme = theme;
  if (!persist) return;
  try {
    window.localStorage.setItem(THEME_KEY, theme);
  } catch {
    // storage unavailable: the choice still applies for this page view
  }
}
