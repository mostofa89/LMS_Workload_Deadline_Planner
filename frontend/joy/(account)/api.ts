"use client";

import { hasAccessToken, req } from "@/lib/api-remote";

let token = "";

let refreshing: Promise<number> | null = null;

export function setToken(value: string) {
  token = value;
}

function send(
  path: string,
  method: string,
  body?: unknown
) {
  const headers = new Headers();

  if (token) {
    headers.set("Authorization", "Bearer " + token);
  }

  if (body !== undefined) {
    headers.set("Content-Type", "application/json");
  }

  if (
    path === "/auth/refresh" ||
    path === "/auth/logout"
  ) {
    const csrf = document.cookie.match(
      /(?:^|;\s*)lms_csrf=([^;]+)/
    );

    headers.set(
      "X-CSRF-Token",
      decodeURIComponent(csrf?.[1] ?? "")
    );
  }

  return fetch("/api/v1" + path, {
    method,
    headers,
    credentials: "same-origin",
    body: JSON.stringify(body),
    cache: "no-store",
    signal: AbortSignal.timeout(15000),
  });
}

/** Renews the session. Resolves to 200, or to the status that stopped it (503 if nothing answered). */
export function restore(): Promise<number> {
  if (!refreshing) {
    refreshing = send("/auth/refresh", "POST")
      .then(async (response) => {
        token = response.ok
          ? (await response.json()).access_token || ""
          : "";

        return token ? 200 : response.ok ? 401 : response.status;
      })
      .catch(() => {
        token = "";
        return 503;
      })
      .finally(() => {
        refreshing = null;
      });
  }

  return refreshing;
}

export async function api<T = { message: string }>(
  path: string,
  method = "GET",
  body?: unknown
): Promise<T> {
  // Inside the shared app shell, use its access token and single refresh queue.
  if (hasAccessToken()) {
    return req<T>(path, { method, body: JSON.stringify(body) });
  }
  const before = token;

  let response = await send(path, method, body);

  if (
    response.status === 401 &&
    before &&
    path !== "/auth/logout"
  ) {
    if (
      (token && token !== before) ||
      (await restore()) === 200
    ) {
      response = await send(path, method, body);
    }

    if (response.status === 401) {
      window.dispatchEvent(
        new Event("session-expired")
      );
    }
  }

  const data = await response.json().catch(() => null);

  if (!response.ok) {
    // FastAPI validation errors send "detail" as a list, not as text.
    const detail = Array.isArray(data?.detail)
      ? data.detail.map((d: { msg?: string }) => d.msg).join(", ")
      : data?.detail;

    throw Object.assign(
      new Error(
        data?.error ||
        detail ||
        `Request failed (${response.status})`
      ),
      { code: data?.code }
    );
  }

  return data as T;
}

export type Login = {
  status:
    | "authenticated"
    | "mfa_required"
    | "mfa_enrollment_required"
    | "signup_required";

  access_token?: string;
  mfa_token?: string;
  methods?: string[];
  signup_token?: string;
  email?: string;
  full_name?: string;
};