// Shared — used by several features (not tied to one of F1–F25)

import { saveBlob } from "@/lib/download";

/** Download rows as a CSV file (client-side, from data already loaded from the API). */
export function downloadCsv(filename: string, rows: Record<string, unknown>[]) {
  if (!rows.length) return;
  const cols = Object.keys(rows[0]);
  const cell = (v: unknown) => {
    const t = v === null || v === undefined ? "" : Array.isArray(v) ? v.join("; ") : String(v);
    // Neutralise spreadsheet formula injection and quote every cell.
    const safe = /^[=+\-@\t\r]/.test(t) ? `'${t}` : t;
    return `"${safe.replace(/"/g, '""')}"`;
  };
  const csv = [cols.map(cell).join(","), ...rows.map((r) => cols.map((c) => cell(r[c])).join(","))].join("\r\n");
  saveBlob(new Blob([csv], { type: "text/csv;charset=utf-8" }), filename);
}
