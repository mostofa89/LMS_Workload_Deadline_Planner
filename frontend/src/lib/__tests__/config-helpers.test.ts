import { describe, expect, it } from "vitest";
import {
  isoToLocalInput, localInputToIso, parseSettingInput, settingKind, templateFieldError, templatePlaceholders, termFormError, termProgress,
} from "@/lib/config-helpers";

describe("termProgress", () => {
  it("is 0 before, 100 after, proportional inside", () => {
    expect(termProgress("2026-09-01", "2026-09-11", "2026-08-30")).toBe(0);
    expect(termProgress("2026-09-01", "2026-09-11", "2026-09-06")).toBe(50);
    expect(termProgress("2026-09-01", "2026-09-11", "2026-12-01")).toBe(100);
    expect(termProgress("2026-09-11", "2026-09-01", "2026-09-05")).toBe(0); // inverted range
  });
});

describe("termFormError", () => {
  const ok = { code: "F27", name: "Fall 2027", start_date: "2027-09-01", end_date: "2028-01-15" };
  it("accepts a valid term and requires a code only when creating", () => {
    expect(termFormError(ok, true)).toBeNull();
    expect(termFormError({ ...ok, code: "" }, true)).toMatch(/code/);
    expect(termFormError({ ...ok, code: "" }, false)).toBeNull();
  });
  it("rejects missing names and inverted or equal dates", () => {
    expect(termFormError({ ...ok, name: " " }, false)).toMatch(/name/);
    expect(termFormError({ ...ok, end_date: ok.start_date }, false)).toMatch(/end after/);
    expect(termFormError({ ...ok, end_date: "" }, false)).toMatch(/start and an end/);
  });
});

describe("template validation", () => {
  const allowed = ["title", "course", "when"];
  it("finds placeholders and ignores doubled braces", () => {
    expect(templatePlaceholders("{title} due {when} {{literal}}").sort()).toEqual(["title", "when"]);
  });
  it("accepts known placeholders and rejects unknown, malformed or empty text", () => {
    expect(templateFieldError("{course}: {title}", allowed, 200, "title")).toBeNull();
    expect(templateFieldError("{password}", allowed, 200, "title")).toMatch(/\{password\}/);
    expect(templateFieldError("{title!r}", allowed, 200, "title")).toMatch(/Unknown placeholder/);
    expect(templateFieldError("Due {title", allowed, 200, "title")).toMatch(/unmatched brace/);
    expect(templateFieldError("   ", allowed, 200, "title")).toMatch(/empty/);
    expect(templateFieldError("x".repeat(201), allowed, 200, "title")).toMatch(/at most 200/);
  });
});

describe("settings input", () => {
  it("chooses an editor from the default's type", () => {
    expect(settingKind(true)).toBe("boolean");
    expect(settingKind(7)).toBe("number");
    expect(settingKind([1, 2])).toBe("json");
    expect(settingKind({ a: 1 })).toBe("json");
  });
  it("parses numbers and JSON, and reports bad input", () => {
    expect(parseSettingInput("number", "24")).toEqual({ value: 24 });
    expect(parseSettingInput("number", "").error).toBeDefined();
    expect(parseSettingInput("json", "[2880, 60]")).toEqual({ value: [2880, 60] });
    expect(parseSettingInput("json", "[2880,").error).toMatch(/valid JSON/);
    expect(parseSettingInput("boolean", "true")).toEqual({ value: true });
  });
});

describe("datetime-local conversion", () => {
  it("round-trips a local time through ISO with an offset", () => {
    const iso = localInputToIso("2026-11-20T23:59");
    expect(iso.endsWith("Z")).toBe(true);
    expect(isoToLocalInput(iso)).toBe("2026-11-20T23:59");
    expect(isoToLocalInput(null)).toBe("");
    expect(isoToLocalInput("not a date")).toBe("");
  });
});
