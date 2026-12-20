// lib/todayKpis.ts
// AA-1318 (root ADR 0025 decision 1: at most four KPI tiles, under the list) — the rule that picks the KPI tiles of the
// Booking Today page (app/(staff)/today/_parts/TodayKpis.tsx holds the tiles, their order and reads). Moved here from
// TodayKpis.tsx by AA-1434 so it is testable under node --test (lib/todayRoles.test.mjs).
// AA-1434 (standard roles, tech lead S314): a tile is shown only when its number's read is granted AND the page its
// link opens is one the person can open (capabilities and the role's tabs, settings row role_tabs, bk-101;
// lib/rbac.ts canSeePage, passed in as `canOpen`), so a role sees only the tiles of its tabs and an administrator every
// tile. Pure (no imports), so node --test runs it.

/** One KPI tile: the permissions its number's read needs (all of them) and the page its link opens. */
export interface KpiRule<K extends string = string> {
  key: K;
  perms: readonly string[];
  page: string;
}

/** ADR 0025 decision 1: at most four KPI tiles. */
const MAX_TILES = 4; // technical-constant: ADR 0025 decision 1 caps the KPI row at four (layout)

/** The tiles of `rules` a holder of `permissions` sees, in order, at most four; `canOpen`: may she open the page. */
export function kpiKeys<K extends string>(
  rules: readonly KpiRule<K>[],
  permissions: readonly string[],
  canOpen: (path: string) => boolean = () => true,
): K[] {
  return rules
    .filter((k) => k.perms.every((p) => permissions.includes(p)) && canOpen(k.page))
    .map((k) => k.key)
    .slice(0, MAX_TILES);
}
