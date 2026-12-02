// lib/retiredRoutes.ts — S301 (AA-1225): staff routes that were retired but may still be bookmarked or typed. Each one
// redirects to the live page that took over its job (next.config.ts `redirects()`), so an old link lands somewhere
// useful instead of the case workspace reading a case called "new" or a page with no rule. A temporary redirect (307),
// not 308: a browser does not keep it for good, so a route built again later is never hidden behind a cached redirect.
// lib/figmaCoverage.test.mjs checks that no source has a page and every destination has one.

export interface RetiredRoute {
  /** Next.js redirect source (`:param*` matches the rest of the path). */
  source: string;
  /** A live staff page. */
  destination: string;
  /** Why it is retired (shown nowhere; for the next reader). */
  why: string;
}

export const RETIRED_ROUTES: readonly RetiredRoute[] = [
  // Root ADR 0019 d8, AA-1046.
  {
    source: "/cases/new",
    destination: "/cases",
    why: "A staff-made trip case was always a B2C case; the API answers 410.",
  },
  // AA-1260 (S300 UI audit): Price readiness listed the same tours as Price setup with other numbers; Price setup now
  // shows the same statuses, the can-operate check and its filter, and the readiness CSV. The query keys (status,
  // country, q, operable) are the same on both pages, and Next keeps the query on a redirect.
  {
    source: "/pricing/readiness",
    destination: "/pricing/workbench",
    why: "Folded into Price setup: one list of tours, one set of numbers.",
  },
  // AA-1029, AA-1153 (S301 decision, AA-1225).
  {
    source: "/suppliers/rate-sheets/:id*",
    destination: "/suppliers",
    why: "The wave-2 rate-sheet review placeholder: the import and its review live on the supplier detail.",
  },
];

/** The entries of next.config.ts `redirects()`. */
export function retiredRedirects(): { source: string; destination: string; permanent: false }[] {
  return RETIRED_ROUTES.map(({ source, destination }) => ({ source, destination, permanent: false }));
}
