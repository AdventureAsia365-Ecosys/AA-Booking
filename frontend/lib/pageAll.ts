// lib/pageAll.ts
// AA-1214 — read every row of an offset-paged list API without asking for more than its `limit` cap.
// The Booking list endpoints cap `limit` (FastAPI `le=…`); a request above the cap answers HTTP 422. A picker that
// needs the whole list (every active supplier of a category, for a <Select>) pages through it here at the cap, and
// stops after `maxPages` so a runaway total cannot loop forever (`truncated` says so).
// Pure module (no "@/" imports): lib/pageAll.test.mjs runs it with node --test.

export interface OffsetPage<T> {
  items: T[];
  total: number;
}

export interface AllPages<T> {
  items: T[];
  total: number;
  /** True when `maxPages` stopped the read before `total` rows came back. */
  truncated: boolean;
}

/**
 * Calls `fetchPage(limit, offset)` with `limit = pageSize` and the next offset until `total` rows (or a short or empty
 * page) came back, at most `maxPages` times. `pageSize` must not exceed the API cap.
 */
export async function fetchAllPages<T>(
  fetchPage: (limit: number, offset: number) => Promise<OffsetPage<T>>,
  { pageSize, maxPages = 20 }: { pageSize: number; maxPages?: number },
): Promise<AllPages<T>> {
  if (!Number.isInteger(pageSize) || pageSize < 1) throw new Error("pageSize must be a positive integer");
  const items: T[] = [];
  let total = 0;
  for (let page = 0; page < maxPages; page++) {
    const res = await fetchPage(pageSize, page * pageSize);
    total = res.total;
    items.push(...res.items);
    if (res.items.length < pageSize || items.length >= total) return { items, total, truncated: false };
  }
  return { items, total, truncated: items.length < total };
}
