// ui/booking/priceWorkbench.test.mjs — AA-1091: Price setup helpers (next step links, the component set saved after
// accepting suggestions, import problem lines, bulk action skip reasons).
// Run: node --test ui/booking/priceWorkbench.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  canCreateInDrawer,
  countryCodeFor,
  drawerFromQuery,
  drawerHref,
  drawerQuery,
  itemForOption,
  mergeComponents,
  optionKindFor,
  outOfCatalog,
  problemLine,
  problemsBySheet,
  serviceTypeFor,
  skippedReasons,
  stepHref,
  tourName,
  waitsForActivation,
} from "./priceWorkbench.ts";

const KEY = "aa109100-0000-4000-8000-000000000001";

test("every next step links to the page where it is done", () => {
  assert.equal(stepHref("add_components", KEY), `/catalog/trip-plans/${KEY}?tab=components`);
  assert.equal(stepHref("fix_inactive", KEY), `/catalog/trip-plans/${KEY}?tab=components`);
  assert.equal(stepHref("load_rates", KEY), "/suppliers");
  assert.equal(stepHref("approve_fx", KEY), "/pricing/rules?tab=fx");
  assert.equal(stepHref("approve_rule", KEY), "/pricing/rules");
  assert.equal(stepHref("recompute", KEY), `/catalog/trip-plans/${KEY}/commercial`);
  assert.equal(stepHref("make_sellable", KEY), `/catalog/trip-plans/${KEY}`);
  assert.equal(stepHref("done", "a b"), "/catalog/trip-plans/a%20b");
  assert.equal(stepHref("not_served", KEY), null); // AA-1128: the trip plan page would 404
});

test("a tour out of the catalog is told paused, retired or gone; a served or unknown one is not flagged", () => {
  assert.equal(outOfCatalog({ in_catalog: true, catalog_state: "served" }), null);
  assert.equal(outOfCatalog({ in_catalog: null, catalog_state: null }), null);
  assert.equal(outOfCatalog({ in_catalog: false, catalog_state: "paused" }), "paused");
  assert.equal(outOfCatalog({ in_catalog: false, catalog_state: "retired" }), "retired");
  assert.equal(outOfCatalog({ in_catalog: false, catalog_state: "not_in_catalog" }), "gone");
  assert.equal(outOfCatalog({ in_catalog: false, catalog_state: null }), "gone");
});

test("a tour without a title is named by a short label, never the full key", () => {
  assert.equal(tourName({ title: "Invented Ridge Trek", tour_key: KEY }, "Tour"), "Invented Ridge Trek");
  assert.equal(tourName({ title: null, tour_key: KEY }, "Tour"), "Tour aa109100");
});

test("accepted suggestions are added to the plan's set, removed items leave it, each item once a day", () => {
  const current = [
    { day_no: 2, service_id: "sv-guide", hotel_room_type_id: null },
    { day_no: 1, hotel_room_type_id: "rt-1", service_id: null },
  ];
  const accepted = [{ day_no: 1, hotel_room_type_id: "rt-1" }, { day_no: 3, service_id: "sv-jeep" }];
  assert.deepEqual(mergeComponents(current, accepted, [{ day_no: 2, service_id: "sv-guide" }]), [
    { day_no: 1, hotel_room_type_id: "rt-1" },
    { day_no: 3, service_id: "sv-jeep" },
  ]);
  assert.deepEqual(mergeComponents([], []), []);
});

test("a hotel night keeps its board on Save, also when a suggestion for the same night is accepted (AA-1187)", () => {
  const current = [
    { day_no: 1, hotel_room_type_id: "rt-1", service_id: null, meal_plan: "HB" },
    { day_no: 2, hotel_room_type_id: "rt-1", service_id: null, meal_plan: null },
    { day_no: 2, service_id: "sv-guide", hotel_room_type_id: null, meal_plan: null },
  ];
  assert.deepEqual(mergeComponents(current, [{ day_no: 1, hotel_room_type_id: "rt-1" }]), [
    { day_no: 1, hotel_room_type_id: "rt-1", meal_plan: "HB" },
    { day_no: 2, service_id: "sv-guide" },
    { day_no: 2, hotel_room_type_id: "rt-1" },
  ]);
});

test("import problems read as sheet, row, column and message, grouped in workbook order", () => {
  assert.equal(
    problemLine({ sheet: "Prices", row: 3, column: "Valid from", message: "overlaps row 2" }),
    "Prices, row 3, Valid from: overlaps row 2",
  );
  assert.equal(problemLine({ sheet: "Tours", row: null, column: null, message: "no rows" }), "Tours: no rows");
  const groups = problemsBySheet([
    { sheet: "Departures" },
    { sheet: "Tours" },
    { sheet: "Other" },
    { sheet: "Tours" },
  ]);
  assert.deepEqual(groups.map(([s, l]) => [s, l.length]), [["Tours", 2], ["Departures", 1], ["Other", 1]]);
});

test("skipped reasons are counted, most frequent first", () => {
  assert.deepEqual(
    skippedReasons([
      { outcome: "done", reason: null },
      { outcome: "skipped", reason: "no_components" },
      { outcome: "skipped", reason: "has_supplier_price" },
      { outcome: "skipped", reason: "no_components" },
      { outcome: "skipped", reason: null },
    ]),
    [["no_components", 2], ["has_supplier_price", 1], ["other", 1]],
  );
});

// AA-1258: the tour drawer of Price setup lives in the URL.
const query = (qs) => {
  const params = new URLSearchParams(qs);
  return (k) => params.get(k) ?? "";
};

test("the drawer opens from ?tour=&tab=, on Hotels & services unless the tab is versions", () => {
  assert.deepEqual(drawerFromQuery(query(`tour=${KEY}&tab=versions`)), { tourKey: KEY, tab: "versions" });
  assert.deepEqual(drawerFromQuery(query(`tour=${KEY}&tab=components`)), { tourKey: KEY, tab: "components" });
  assert.deepEqual(drawerFromQuery(query(`tour=${KEY}`)), { tourKey: KEY, tab: "components" });
  assert.deepEqual(drawerFromQuery(query(`tour=${KEY}&tab=other`)), { tourKey: KEY, tab: "components" });
  assert.equal(drawerFromQuery(query("q=lagoon&tab=versions")), null);
  assert.equal(drawerFromQuery(query("")), null);
});

test("the older ?versions=<tour key> link still opens the Versions tab; ?tour= wins over it", () => {
  assert.deepEqual(drawerFromQuery(query(`versions=${KEY}`)), { tourKey: KEY, tab: "versions" });
  assert.deepEqual(drawerFromQuery(query(`versions=other&tour=${KEY}&tab=components`)), { tourKey: KEY, tab: "components" });
});

test("opening and closing write one URL form and drop the old key", () => {
  assert.deepEqual(drawerQuery({ tourKey: KEY, tab: "versions" }), { tour: KEY, tab: "versions", version: null, versions: null });
  assert.deepEqual(drawerQuery(null), { tour: null, tab: null, version: null, versions: null });
});

test("a link to one version opens it on the Versions tab only, and closing drops it", () => {
  assert.deepEqual(drawerFromQuery(query(`tour=${KEY}&tab=versions&version=v-1`)), { tourKey: KEY, tab: "versions", version: "v-1" });
  assert.deepEqual(drawerFromQuery(query(`tour=${KEY}&tab=components&version=v-1`)), { tourKey: KEY, tab: "components" });
  assert.equal(drawerQuery({ tourKey: KEY, tab: "versions" }).version, null);
});

test("the link to a tour's drawer round-trips through the query reader", () => {
  const href = drawerHref("a b/c", "versions");
  assert.equal(href, "/pricing/workbench?tour=a%20b%2Fc&tab=versions");
  assert.deepEqual(drawerFromQuery(query(href.split("?")[1])), { tourKey: "a b/c", tab: "versions" });
});

// AA-1259: an unmatched need resolved inside the drawer.
test("a hotel night searches room types, every other need services", () => {
  assert.equal(optionKindFor("hotel"), "room_type");
  for (const kind of ["transfer", "guide", "entrance", "activity", "meal", "unknown"]) assert.equal(optionKindFor(kind), "service");
});

test("a new service starts with the need's kind as its type, an activity otherwise", () => {
  assert.equal(serviceTypeFor("transfer"), "transfer");
  assert.equal(serviceTypeFor("meal"), "meal");
  assert.equal(serviceTypeFor("hotel"), "activity");
  assert.equal(serviceTypeFor("boat"), "activity");
});

test("a picked or created item lands on the need's day and joins the saved set", () => {
  const room = itemForOption({ kind: "room_type", id: "rt-1" }, 2);
  const svc = itemForOption({ kind: "service", id: "svc-1" }, 3);
  assert.deepEqual(room, { day_no: 2, hotel_room_type_id: "rt-1" });
  assert.deepEqual(svc, { day_no: 3, service_id: "svc-1" });
  assert.deepEqual(mergeComponents([{ day_no: 1, service_id: "svc-0" }], [room, svc]), [
    { day_no: 1, service_id: "svc-0" },
    { day_no: 2, hotel_room_type_id: "rt-1" },
    { day_no: 3, service_id: "svc-1" },
  ]);
});

test("the tour's country name finds its ISO code; an unknown or empty one gives none", () => {
  const countries = [{ iso2: "VN", name: "Vietnam" }, { iso2: "LA", name: "Laos" }];
  assert.equal(countryCodeFor("Vietnam", countries), "VN");
  assert.equal(countryCodeFor(" laos ", countries), "LA");
  assert.equal(countryCodeFor("VN", countries), "VN");
  assert.equal(countryCodeFor("Invented Land", countries), "");
  assert.equal(countryCodeFor(null, countries), "");
});

test("the drawer never sends staff to another page for a missing hotel or service", () => {
  const read = (p) => readFileSync(new URL(`../../app/(staff)/pricing/workbench/_parts/${p}`, import.meta.url), "utf8");
  const drawer = read("ComponentsDrawer.tsx");
  const need = read("UnmatchedNeed.tsx");
  assert.doesNotMatch(drawer, /href=\{?["'`]\/(suppliers\/new|hotels|services)/, "no same-tab link out of the drawer");
  assert.doesNotMatch(need, /href=\{?["'`]\/(hotels|services)/);
  // The only link left (a new supplier needs a second person to activate it) opens a new tab.
  assert.match(need, /href="\/suppliers\/new" target="_blank"/);
});

test("only a holder of supply.write and supplier.activate creates from the drawer", () => {
  assert.equal(canCreateInDrawer(["trip_plan.write", "supply.write", "supplier.activate"]), true);
  // The seeded custom role "Product, ops & accounting": a maker, so a record it creates would start inactive.
  assert.equal(canCreateInDrawer(["trip_plan.write", "supply.write"]), false);
  assert.equal(canCreateInDrawer(["trip_plan.write"]), false);
  assert.equal(canCreateInDrawer([]), false);
});

test("a created record that is not active waits for a second person", () => {
  assert.equal(waitsForActivation("active"), false);
  assert.equal(waitsForActivation("inactive"), true);
  assert.equal(waitsForActivation(undefined), true);
});

test("the drawer gates Create on both rights and never adds an inactive record", () => {
  const read = (p) => readFileSync(new URL(`../../app/(staff)/pricing/workbench/_parts/${p}`, import.meta.url), "utf8");
  assert.match(read("UnmatchedNeed.tsx"), /canCreateInDrawer\(/);
  const sheet = read("CreateSupplySheet.tsx");
  // Each sheet checks the created record's status before it adds a room type or hands the item back.
  assert.equal((sheet.match(/waitsForActivation\(/g) ?? []).length, 2);
  assert.ok(sheet.indexOf("waitsForActivation(made.status)") < sheet.indexOf("createRoomType("), "status checked before the room type");
});
