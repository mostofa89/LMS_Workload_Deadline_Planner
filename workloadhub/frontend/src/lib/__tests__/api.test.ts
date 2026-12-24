import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, AuthError, API_BASE, authApi, extendedApi, remoteApi, setAccessToken } from "@/lib/api-remote";
import { errorMessage } from "@/lib/api";
import { PAGE_PERMISSIONS, ROLES } from "@/lib/constants";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

afterEach(() => {
  vi.restoreAllMocks();
  setAccessToken(null);
});

describe("api client", () => {
  it("uses one base URL and never sends a role header", async () => {
    setAccessToken("tok");
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, []));
    await remoteApi.getCourses();
    const [url, init] = spy.mock.calls[0];
    expect(url).toBe(`${API_BASE}/app/courses`);
    const h = new Headers((init as RequestInit).headers);
    expect(h.get("Authorization")).toBe("Bearer tok");
    expect(h.has("X-Role")).toBe(false);
  });

  it("refreshes once on 401 and retries", async () => {
    setAccessToken("old");
    const spy = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(json(401, { error: { code: "TOKEN_EXPIRED", message: "expired" } }))
      .mockResolvedValueOnce(json(200, { access_token: "new" }))
      .mockResolvedValueOnce(json(200, [{ id: "1" }]));
    const out = await remoteApi.getCourses();
    expect(out).toEqual([{ id: "1" }]);
    expect(String(spy.mock.calls[1][0])).toContain("/auth/refresh");
    expect(new Headers((spy.mock.calls[2][1] as RequestInit).headers).get("Authorization")).toBe("Bearer new");
  });

  it("maps server errors to typed errors with the server's message", async () => {
    setAccessToken("t");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json(403, { error: { code: "FORBIDDEN", message: "Not allowed" } }));
    const err = await extendedApi.getUsers().catch((e) => e);
    expect(err).toBeInstanceOf(AuthError);
    expect(err.status).toBe(403);
    expect(errorMessage(err)).toBe("Not allowed");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json(422, { error: { code: "VALIDATION_ERROR", message: "Bad" } }));
    const v = await extendedApi.getUsers().catch((e) => e);
    expect(v).toBeInstanceOf(ApiError);
    expect(v).not.toBeInstanceOf(AuthError);
  });

  it("keeps the access token out of web storage", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, { status: "authenticated", access_token: "abc" }));
    await authApi.login("a@b.edu", "pw");
    expect(JSON.stringify({ ...localStorage })).not.toContain("abc");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("abc");
  });
});

describe("constants", () => {
  it("defines every role once, including superadmin", () => {
    const keys = ROLES.map((r) => r.role);
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys).toContain("superadmin");
  });
  it("page guards reference known paths", () => {
    for (const [prefix] of PAGE_PERMISSIONS) expect(prefix.startsWith("/")).toBe(true);
  });
});
