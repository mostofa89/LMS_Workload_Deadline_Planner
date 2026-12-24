import { describe, expect, it, vi } from "vitest";
import { downloadCsv } from "@/lib/csv";

describe("downloadCsv", () => {
  it("quotes cells and neutralises spreadsheet formulas", async () => {
    let blob: Blob | null = null;
    URL.createObjectURL = vi.fn((b: Blob) => { blob = b; return "blob:x"; });
    URL.revokeObjectURL = vi.fn();
    downloadCsv("x.csv", [{ a: '=HYPERLINK("x")', b: 'say "hi"', c: ["p", "q"] }]);
    const text = await (blob as unknown as Blob).text();
    expect(text).toContain(`"'=HYPERLINK(""x"")"`);
    expect(text).toContain(`"say ""hi"""`);
    expect(text).toContain(`"p; q"`);
  });
});
