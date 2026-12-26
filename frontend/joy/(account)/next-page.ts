const KEY = "next";

/** The sign-in address that brings the visitor back to the page they are on. */
export function loginPath() {
  const { pathname, search } = window.location;

  return "/login?next=" + encodeURIComponent(pathname + search);
}

/** Keeps ?next= until sign-in finishes; it must survive /two-factor and the trip to an SSO provider. */
export function saveNext() {
  const next = new URLSearchParams(window.location.search).get("next");

  if (next) {
    sessionStorage.setItem(KEY, next);
  }
}

/** Where to go after sign-in. Used once, so it can't affect a later sign-in. */
export function takeNext() {
  const next = sessionStorage.getItem(KEY) ?? "";

  sessionStorage.removeItem(KEY);

  // Only a path on this site. Browsers read "//x" and "/\x" as another host,
  // and drop tabs and line breaks, which would turn "/<tab>/x" into "//x".
  return /^\/(?!\/)[^\\\t\r\n]*$/.test(next) ? next : "/dashboard";
}
