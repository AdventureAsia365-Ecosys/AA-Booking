// ui/booking/priceWorkbench.ts
// AA-1091 — pure helpers of Pricing → Price setup and the trip plan Components tab: where each next step is done,
// the tour drawer in the URL (AA-1258),
// the component set saved after staff accept suggestions (PUT …/components replaces the whole set, so the accepted
// items are added to what the plan has, never applied without a click), the import problem lines and the result
// counts of a bulk action.
//
// Import-free on purpose: priceWorkbench.test.mjs loads this file with Node's type stripping (`npm run test:unit`).

export type Step =
  | "not_served"
  | "add_components"
  | "fix_inactive"
  | "load_rates"
  | "approve_fx"
  | "approve_rule"
  | "recompute"
  | "make_sellable"
  | "done";

/** The staff page where the next step of a plan is done; null for a tour out of the catalog (paused or retired in
 *  CIS): the trip plan page reads the tour from the catalog and would answer 404 (AA-1128). */
export function stepHref(step: Step, tourKey: string): string | null {
  if (step === "not_served") return null;
  const plan = `/catalog/trip-plans/${encodeURIComponent(tourKey)}`;
  switch (step) {
    case "add_components":
    case "fix_inactive":
      return `${plan}?tab=components`;
    case "load_rates":
      return "/suppliers";
    case "approve_fx":
      return "/pricing/rules?tab=fx";
    case "approve_rule":
      return "/pricing/rules";
    case "recompute":
      return `${plan}/commercial`;
    default:
      return plan;
  }
}

/** AA-1128: what the pages say about a tour that is not in the CIS catalog now. */
export type OutOfCatalog = "paused" | "retired" | "gone";

/** Why a plan's tour is not served, from the API's in_catalog / catalog_state; null = served (or unknown). A paused
 *  tour (temporary in CIS) is never called "no longer in the catalog". */
export function outOfCatalog(row: { in_catalog: boolean | null; catalog_state?: string | null }): OutOfCatalog | null {
  if (row.in_catalog !== false) return null;
  if (row.catalog_state === "paused") return "paused";
  if (row.catalog_state === "retired") return "retired";
  return "gone";
}

/** The tour's name on a list: its CIS title, else (the tour has left the catalog view, so its title too) a short
 *  plain label with the first block of the key, never the full UUID. */
export function tourName(row: { title: string | null; tour_key: string }, fallback: string): string {
  if (row.title) return row.title;
  return `${fallback} ${row.tour_key.split("-")[0]}`;
}

/** AA-1258: the tab of a tour's drawer on Price setup. */
export type DrawerTab = "components" | "versions";

/** AA-1258: the tour drawer open on Price setup. */
export interface TourDrawer {
  tourKey: string;
  tab: DrawerTab;
  /** AA-1394: the price version open on the Versions tab (`&version=<id>`), absent for the list of versions. */
  version?: string;
}

/** AA-1258 (S300 audit J-05): the tour drawer lives in the URL, `?tour=<tour key>&tab=components|versions`, so a reload,
 *  the back button or a shared link opens the same tour on the same tab. The older `?versions=<tour key>` (the trip
 *  plan's commercial drawer before AA-1258, bookmarks) still opens the Versions tab. AA-1394: `&version=<id>` opens
 *  that version (the business owner's Today links a waiting version to its diff). An unknown tab is Hotels &
 *  services. */
export function drawerFromQuery(get: (key: string) => string): TourDrawer | null {
  const tour = get("tour");
  if (tour) {
    const tab = get("tab") === "versions" ? "versions" : "components";
    const version = tab === "versions" ? get("version") : "";
    return version ? { tourKey: tour, tab, version } : { tourKey: tour, tab };
  }
  const legacy = get("versions");
  return legacy ? { tourKey: legacy, tab: "versions" } : null;
}

/** AA-1258: the URL query changes that open `open` (or close the drawer when null); the old `versions` key is always
 *  dropped, so the URL carries one form only. */
export function drawerQuery(open: TourDrawer | null): Record<string, string | null> {
  return { tour: open?.tourKey ?? null, tab: open?.tab ?? null, version: open?.version ?? null, versions: null };
}

/** AA-1258: the Price setup link that opens a tour's drawer on a tab. */
export function drawerHref(tourKey: string, tab: DrawerTab): string {
  return `/pricing/workbench?tour=${encodeURIComponent(tourKey)}&tab=${tab}`;
}

export interface ItemRef {
  day_no: number;
  hotel_room_type_id?: string | null;
  service_id?: string | null;
  /** AA-1187: a hotel night's board (RO, BB, HB, FB, AI); null = the default BB. A service never has one. */
  meal_plan?: string | null;
}

function key(i: ItemRef): string {
  return `${i.day_no}|${i.hotel_room_type_id ?? ""}|${i.service_id ?? ""}`;
}

/** The plan's new set: its current items (minus the removed ones) plus the accepted ones, each item once a day.
 *  AA-1187: PUT …/components replaces the whole set, boards included, so a hotel night keeps the board it has (an
 *  accepted suggestion for the same night keeps it too); dropping it here reset every board to BB on Save. */
export function mergeComponents(current: ItemRef[], accepted: ItemRef[], removed: ItemRef[] = []): ItemRef[] {
  const gone = new Set(removed.map(key));
  const out = new Map<string, ItemRef>();
  for (const item of [...current.filter((c) => !gone.has(key(c))), ...accepted]) {
    const board = item.meal_plan ?? out.get(key(item))?.meal_plan ?? null;
    const clean: ItemRef = item.hotel_room_type_id
      ? { day_no: item.day_no, hotel_room_type_id: item.hotel_room_type_id, ...(board ? { meal_plan: board } : {}) }
      : { day_no: item.day_no, service_id: item.service_id ?? null };
    out.set(key(clean), clean);
  }
  return [...out.values()].sort((a, b) => a.day_no - b.day_no || key(a).localeCompare(key(b)));
}

/** One line per import problem: "Prices, row 3, Valid from: overlaps row 2 …". */
export function problemLine(p: { sheet: string; row: number | null; column: string | null; message: string }): string {
  const where = [p.sheet, p.row ? `row ${p.row}` : null, p.column].filter(Boolean).join(", ");
  return `${where}: ${p.message}`;
}

/** The problems grouped by sheet, in the workbook's order. */
export function problemsBySheet<P extends { sheet: string }>(problems: P[]): [string, P[]][] {
  const order = ["Tours", "Components", "Prices", "Departures"];
  const groups = new Map<string, P[]>();
  for (const p of problems) groups.set(p.sheet, [...(groups.get(p.sheet) ?? []), p]);
  return [...groups.entries()].sort(
    (a, b) => (order.indexOf(a[0]) + 1 || 99) - (order.indexOf(b[0]) + 1 || 99) || a[0].localeCompare(b[0]),
  );
}

/** The reasons of the skipped plans of a bulk action, most frequent first. */
export function skippedReasons(results: { outcome: string; reason: string | null }[]): [string, number][] {
  const counts = new Map<string, number>();
  for (const r of results) {
    if (r.outcome === "skipped") counts.set(r.reason ?? "other", (counts.get(r.reason ?? "other") ?? 0) + 1);
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

// ── AA-1259: resolve an unmatched need inside the drawer ─────────────────────────────────────────────────────────

/** What GET /booking/supply/options lists for a need: room types for a hotel night, services for everything else. */
export function optionKindFor(needKind: string): "room_type" | "service" {
  return needKind === "hotel" ? "room_type" : "service";
}

const SERVICE_TYPES_OF_NEEDS = ["activity", "transfer", "guide", "entrance", "meal"] as const;

/** The service type a new service for a need starts with (the need's kind when it is one, else an activity). */
export function serviceTypeFor(needKind: string): (typeof SERVICE_TYPES_OF_NEEDS)[number] {
  return (SERVICE_TYPES_OF_NEEDS as readonly string[]).includes(needKind)
    ? (needKind as (typeof SERVICE_TYPES_OF_NEEDS)[number])
    : "activity";
}

/** The item a picked or created room type / service adds on the need's day. */
export function itemForOption(option: { kind: "room_type" | "service"; id: string }, dayNo: number): ItemRef {
  return option.kind === "room_type" ? { day_no: dayNo, hotel_room_type_id: option.id } : { day_no: dayNo, service_id: option.id };
}

/** The ISO code of the tour's country (the suggestions answer its name) among Booking's countries; "" when unknown. */
export function countryCodeFor(name: string | null | undefined, countries: readonly { iso2: string; name: string }[]): string {
  const want = (name ?? "").trim().toLowerCase();
  if (!want) return "";
  return countries.find((c) => c.name.trim().toLowerCase() === want || c.iso2.toLowerCase() === want)?.iso2 ?? "";
}

/** AA-1259 review: the rights that let staff create a hotel or service from the drawer. A record made without
 *  ``supplier.activate`` starts inactive (backend records.create_record, maker-checker), an inactive hotel takes no room
 *  type (409 hotel_inactive) and an inactive service cannot join a tour (422 unknown_component), so the drawer offers
 *  Create only to a holder of both; everyone else keeps Choose existing. */
export const CREATE_IN_DRAWER_RIGHTS = ["supply.write", "supplier.activate"] as const;

export function canCreateInDrawer(permissions: readonly string[]): boolean {
  return CREATE_IN_DRAWER_RIGHTS.every((p) => permissions.includes(p));
}

/** AA-1259 review: a created hotel or service that is not active yet waits for a second person; it must not join the
 *  tour's set (nor, for a hotel, take a room type) until then. */
export function waitsForActivation(status: string | null | undefined): boolean {
  return status !== "active";
}
