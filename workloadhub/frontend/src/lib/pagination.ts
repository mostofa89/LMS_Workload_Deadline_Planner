// Shared — used by several features (not tied to one of F1–F25)

import { useState } from "react";

// ============================================================
// Shared client-side pagination: every list and table in the app
// shows PAGE_SIZE items per page.
// ============================================================

export const PAGE_SIZE = 10;

export interface Paged<T> {
  /** Items on the current page. */
  items: T[];
  /** 1-based current page (clamped to the available pages). */
  page: number;
  pageCount: number;
  total: number;
  /** 1-based index of the first and last item shown (0 when empty). */
  from: number;
  to: number;
  setPage: (page: number) => void;
}

/** Slice of `list` for page `page` (1-based). Pure; used by the hook and the tests. */
export function paginate<T>(list: readonly T[], page: number, pageSize = PAGE_SIZE) {
  const pageCount = Math.max(1, Math.ceil(list.length / pageSize));
  const current = Math.min(Math.max(1, page), pageCount);
  const start = (current - 1) * pageSize;
  const items = list.slice(start, start + pageSize);
  return { items, page: current, pageCount, total: list.length, from: items.length ? start + 1 : 0, to: start + items.length };
}

/**
 * Paginate a list in the browser. Pass `resetKey` (for example the search text and filters) so a new
 * search starts again on page 1.
 */
export function usePagination<T>(list: readonly T[], resetKey: unknown = null, pageSize = PAGE_SIZE): Paged<T> {
  const [state, setState] = useState({ page: 1, key: resetKey });
  // Reset during render when the filters change (React's recommended pattern; no extra effect pass).
  if (!Object.is(state.key, resetKey)) setState({ page: 1, key: resetKey });
  const page = Object.is(state.key, resetKey) ? state.page : 1;
  return { ...paginate(list, page, pageSize), setPage: (p) => setState({ page: p, key: resetKey }) };
}

/** Page numbers to show, with null for a gap: 1 … 4 5 6 … 12 */
export function pageWindow(page: number, pageCount: number): (number | null)[] {
  if (pageCount <= 7) return Array.from({ length: pageCount }, (_, i) => i + 1);
  const pages = new Set([1, pageCount, page - 1, page, page + 1]);
  const sorted = [...pages].filter((p) => p >= 1 && p <= pageCount).sort((a, b) => a - b);
  const out: (number | null)[] = [];
  sorted.forEach((p, i) => {
    if (i > 0 && p - sorted[i - 1] > 1) out.push(null);
    out.push(p);
  });
  return out;
}
