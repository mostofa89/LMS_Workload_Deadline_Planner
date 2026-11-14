// Shared — used by several features (not tied to one of F1–F25)

// ============================================================
// Shared search: one matching rule for every list in the app.
// A query matches when every word in it appears (case-insensitive)
// in at least one of the item's searchable fields, so "cse 470"
// finds "CSE470 · Software Engineering".
// ============================================================

export type SearchField = string | number | null | undefined | readonly (string | null | undefined)[];

/** Lower-cased words of a query; empty when the query is blank. */
export function searchTerms(query: string): string[] {
  return query.trim().toLowerCase().split(/\s+/).filter(Boolean);
}

/** True when the query is blank or every word of it is found in the fields. */
export function matchesSearch(query: string, ...fields: SearchField[]): boolean {
  const terms = searchTerms(query);
  if (terms.length === 0) return true;
  const haystack = fields
    .flatMap((f) => (Array.isArray(f) ? f : [f]))
    .filter((f) => f !== null && f !== undefined)
    .join(" ")
    .toLowerCase();
  return terms.every((t) => haystack.includes(t));
}

/** Filter a list by a query over the fields `pick` returns for each item. */
export function searchItems<T>(items: readonly T[], query: string, pick: (item: T) => SearchField[]): T[] {
  if (searchTerms(query).length === 0) return [...items];
  return items.filter((item) => matchesSearch(query, ...pick(item)));
}
