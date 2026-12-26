import { describe, expect, it } from "vitest";
import { checkAccess, safeNextPath } from "@/lib/access";
import { matchesSearch, searchItems } from "@/lib/search";
import { PAGE_SIZE, pageWindow, paginate } from "@/lib/pagination";
import type { User } from "@/types";

const user = (role: User["role"]): User => ({ id: "u1", name: "Test", email: "t@example.edu", role, roleName: role, avatarInitials: "T" });

describe("checkAccess", () => {
  it("returns 401 when nobody is signed in", () => {
    expect(checkAccess("/dashboard", null, {}).status).toBe(401);
  });
  it("returns 403 for a page whose permission the role lacks", () => {
    expect(checkAccess("/users", user("student"), {}).status).toBe(403);
    expect(checkAccess("/users/abc", user("student"), {}).status).toBe(403);
  });
  it("allows a page when the permission is granted", () => {
    expect(checkAccess("/users", user("admin"), { "users.access": true }).status).toBe(200);
  });
  it("keeps each role workspace to its own role", () => {
    expect(checkAccess("/admin", user("student"), {}).status).toBe(403);
    expect(checkAccess("/instructor", user("student"), {}).status).toBe(403);
    expect(checkAccess("/instructor", user("instructor"), {}).status).toBe(200);
    expect(checkAccess("/dashboard", user("student"), {}).status).toBe(200);
    expect(checkAccess("/admin", user("superadmin"), {}).status).toBe(200);
  });
  it("lets anyone with grading rights open the gradebook", () => {
    expect(checkAccess("/instructor/grading", user("teaching_assistant"), { "grading.grade": true }).status).toBe(200);
    expect(checkAccess("/instructor/grading", user("student"), {}).status).toBe(403);
  });
  it("opens the helpdesk to anyone with the support permission", () => {
    expect(checkAccess("/support", user("student"), { "support.access": true }).status).toBe(200);
    expect(checkAccess("/support", user("parent"), {}).status).toBe(403);
  });
  it("does not treat a longer path as the same prefix", () => {
    expect(checkAccess("/administrator", user("student"), {}).status).toBe(200);
  });
});

describe("safeNextPath", () => {
  it("accepts same-site paths only", () => {
    expect(safeNextPath("/courses?x=1")).toBe("/courses?x=1");
    expect(safeNextPath("//evil.example")).toBeNull();
    expect(safeNextPath("https://evil.example")).toBeNull();
    expect(safeNextPath("/\\evil.example")).toBeNull();
    expect(safeNextPath(null)).toBeNull();
  });
});

describe("search", () => {
  it("matches every word, case-insensitively, across fields and arrays", () => {
    expect(matchesSearch("cse 470", "CSE470", "Software Engineering")).toBe(true);
    expect(matchesSearch("SOFTWARE", "CSE470", "Software Engineering")).toBe(true);
    expect(matchesSearch("tag-b", "title", ["tag-a", "tag-b"])).toBe(true);
    expect(matchesSearch("missing", "title", undefined, null)).toBe(false);
  });
  it("treats a blank query as matching everything", () => {
    expect(matchesSearch("   ", "anything")).toBe(true);
    expect(searchItems([1, 2, 3], "", (n) => [String(n)])).toEqual([1, 2, 3]);
    expect(searchItems(["alpha", "beta"], "ph", (s) => [s])).toEqual(["alpha"]);
  });
});

describe("pagination", () => {
  const list = Array.from({ length: 23 }, (_, i) => i + 1);
  it("shows ten items per page", () => {
    expect(PAGE_SIZE).toBe(10);
    expect(paginate(list, 1)).toMatchObject({ items: list.slice(0, 10), page: 1, pageCount: 3, total: 23, from: 1, to: 10 });
    expect(paginate(list, 3)).toMatchObject({ items: [21, 22, 23], from: 21, to: 23 });
  });
  it("clamps out-of-range pages and handles empty lists", () => {
    expect(paginate(list, 99).page).toBe(3);
    expect(paginate(list, 0).page).toBe(1);
    expect(paginate([], 1)).toMatchObject({ items: [], pageCount: 1, from: 0, to: 0 });
  });
  it("builds a compact page window with gaps", () => {
    expect(pageWindow(1, 5)).toEqual([1, 2, 3, 4, 5]);
    expect(pageWindow(6, 12)).toEqual([1, null, 5, 6, 7, null, 12]);
    expect(pageWindow(1, 12)).toEqual([1, 2, null, 12]);
  });
});
