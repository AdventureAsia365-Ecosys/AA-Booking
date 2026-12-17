// ui/booking/tripPlans.ts
// AA-996 (Figma audit slice 2) — pure helpers of the trip plan pages: the "N days / N-1 nights" duration, the list
// row subtitle (destinations, else SKU, else a short CIS id), pax band labels and the price matrix editor's draft
// rows → PUT …/prices body with the same row rules as the API (app/catalog/trip_plan_prices.py: validity order, pax
// band order, a price or a net cost, a net cost with its currency, no overlap per channel + currency).
//
// Import-free on purpose: tripPlans.test.mjs loads this file with Node's type stripping (`npm run test:unit`).

/** "7 days / 6 nights", "2 days / 1 night", "1 day"; null when the duration is unknown. */
export function daysNights(days: number | null | undefined): string | null {
  if (!days || days < 1 || !Number.isFinite(days)) return null;
  if (days === 1) return "1 day";
  const nights = days - 1;
  return `${days} days / ${nights} ${nights === 1 ? "night" : "nights"}`;
}

/** The second line of a trip plan row: its places, else its SKU, else a short CIS id (never "No SKU"). */
export function planSubtitle(row: { destinations?: string[] | null; sku: string | null; source_id: string }): string {
  const places = (row.destinations ?? []).filter((p) => p && p.trim());
  if (places.length) return places.join(" · ");
  if (row.sku) return row.sku;
  return `CIS ${row.source_id.slice(0, 8)}`;
}

/** "2 pax", "3–4 pax", "11+ pax". */
export function paxBandLabel(min: number, max: number | null): string {
  if (max === null) return `${min}+ pax`;
  if (max === min) return `${min} pax`;
  return `${min}–${max} pax`;
}

/** "28.5 %" from the API's 4-decimal fraction ("0.2850"); null when missing. */
export function marginLabel(fraction: string | null | undefined): string | null {
  if (fraction === null || fraction === undefined || fraction === "") return null;
  const n = Number(fraction);
  if (!Number.isFinite(n)) return null;
  return `${(Math.round(n * 1000) / 10).toFixed(1)} %`;
}

// ── Price matrix editor ─────────────────────────────────────────────────────

export type Channel = "b2c_tailor_made" | "fixed_departure" | "b2b";

/** One editor row, every field as typed (strings), `key` only for React. */
export interface PriceDraft {
  key: string;
  channel: Channel;
  season: string;
  peak: boolean;
  valid_from: string;
  valid_to: string;
  pax_min: string;
  pax_max: string;
  currency: string;
  amount: string;
  net_amount: string;
  net_currency: string;
  /** A row the cost sheet wrote (AA-1029): sent back as such while it keeps its net cost. */
  computed: boolean;
  /** AA-1075 (bk-15): the child / infant / single supplement values of the row, sent back as read (the editor does
   *  not change them; the cost sheet computes them). Absent when the row has none. */
  pax_prices?: Record<string, string>;
}

export interface PriceRowBody {
  channel: Channel;
  season: string | null;
  peak: boolean;
  valid_from: string;
  valid_to: string;
  pax_min: number;
  pax_max: number | null;
  currency: string;
  amount: string | null;
  net_amount: string | null;
  net_currency: string | null;
  computed: boolean;
}

export interface DraftError {
  /** 0-based row index. */
  row: number;
  field: keyof PriceDraft | "row";
  message: string;
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const MONEY = /^\d{1,10}(\.\d{1,2})?$/;
const PAX = /^\d{1,3}$/;

let seq = 0;

const DAY_MS = 86_400_000;

function isoDayMs(day: string): number | null {
  if (!ISO_DAY.test(day)) return null;
  const ms = Date.parse(`${day}T00:00:00Z`);
  return Number.isFinite(ms) ? ms : null;
}

function msIsoDay(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

/** The travel dates of a price version (both days included): every row of the version lies inside them. */
export interface RowWindow {
  from: string;
  to: string;
}

function usableWindow(w?: RowWindow): RowWindow | undefined {
  return w && ISO_DAY.test(w.from) && ISO_DAY.test(w.to) && w.from <= w.to ? w : undefined;
}

/** The dates after a row: the same length starting the day after it ends, cut to the window. Null when the row's dates
 *  are not usable yet or the window has no day left. */
function datesAfter(row: PriceDraft, win?: RowWindow): { valid_from: string; valid_to: string } | null {
  const from = isoDayMs(row.valid_from);
  const to = isoDayMs(row.valid_to);
  if (from === null || to === null || to < from) return null;
  const first = msIsoDay(to + DAY_MS);
  const last = msIsoDay(to + DAY_MS + (to - from));
  if (!win) return { valid_from: first, valid_to: last };
  return first > win.to ? null : { valid_from: first, valid_to: last > win.to ? win.to : last };
}

function draftAfter(after: PriceDraft, win?: RowWindow): PriceDraft {
  const next: PriceDraft = { ...after, key: `new-${seq}`, season: "", peak: false, amount: "", net_amount: "", computed: false };
  const dates = datesAfter(after, win);
  if (dates) return { ...next, ...dates };
  if (!PAX.test(after.pax_max.trim()) || Number(after.pax_max) >= 999) return next;
  return { ...next, pax_min: String(Number(after.pax_max) + 1), pax_max: "" };
}

/** A new row that does not overlap the last one: the next season after it (same channel, currency, band and window
 *  length, starting the day after it ends); when its dates are not usable yet, the next pax band on the same dates.
 *  Without a row: a fresh 2-pax B2B row for next year. With a `window`, the row starts inside it: the first row covers
 *  the whole window, the next one ends with it, and after its last day comes the next pax band on the same dates. */
export function newDraft(after?: PriceDraft, today?: string, window?: RowWindow): PriceDraft {
  seq += 1;
  const win = usableWindow(window);
  if (after) return draftAfter(after, win);
  const year = Number((today ?? "2026-01-01").slice(0, 4)) + 1;
  return {
    key: `new-${seq}`,
    channel: "b2b",
    season: "",
    peak: false,
    valid_from: win?.from ?? `${year}-01-01`,
    valid_to: win?.to ?? `${year}-12-31`,
    pax_min: "2",
    pax_max: "2",
    currency: "USD",
    amount: "",
    net_amount: "",
    net_currency: "USD",
    computed: false,
  };
}

/** Editor rows from the API rows (a price computed from a net cost is shown blank: it is computed again on save; an
 *  override is kept). */
export function draftsFrom(
  rows: {
    position: number;
    channel: Channel;
    season: string | null;
    peak: boolean;
    valid_from: string;
    valid_to: string;
    pax_min: number;
    pax_max: number | null;
    currency: string;
    amount: string;
    net_amount: string | null;
    net_currency: string | null;
    priced: boolean;
    overridden?: boolean;
    computed?: boolean;
  }[],
): PriceDraft[] {
  return rows.map((r) => ({
    ...paxPricesOf(r),
    key: `row-${r.position}`,
    channel: r.channel,
    season: r.season ?? "",
    peak: r.peak,
    valid_from: r.valid_from,
    valid_to: r.valid_to,
    pax_min: String(r.pax_min),
    pax_max: r.pax_max === null ? "" : String(r.pax_max),
    currency: r.currency,
    amount: r.priced && !r.overridden ? "" : r.amount,
    net_amount: r.net_amount ?? "",
    net_currency: r.net_currency ?? "USD",
    computed: Boolean(r.computed),
  }));
}

export const PAX_PRICE_FIELDS = [
  "child_amount",
  "infant_amount",
  "single_supplement_amount",
  "child_net_amount",
  "infant_net_amount",
  "single_supplement_net_amount",
] as const;

/** AA-1075: `{pax_prices}` with the row's set child / infant / single values, or nothing. */
function paxPricesOf(row: object): { pax_prices?: Record<string, string> } {
  const src = row as Record<string, unknown>;
  const out: Record<string, string> = {};
  for (const k of PAX_PRICE_FIELDS) {
    const v = src[k];
    if (typeof v === "string" && v !== "") out[k] = v;
  }
  return Object.keys(out).length ? { pax_prices: out } : {};
}

function overlaps(a: PriceRowBody, b: PriceRowBody): boolean {
  if (a.channel !== b.channel || a.currency !== b.currency) return false;
  const dates = a.valid_from <= b.valid_to && b.valid_from <= a.valid_to;
  const pax = a.pax_min <= (b.pax_max ?? 999) && b.pax_min <= (a.pax_max ?? 999);
  return dates && pax;
}

/** What is wrong with the first and the last day of a row, per field. */
function dateErrors(d: PriceDraft, win?: RowWindow): [DraftError["field"], string][] {
  const out: [DraftError["field"], string][] = [];
  const okFrom = ISO_DAY.test(d.valid_from);
  if (!okFrom) out.push(["valid_from", "Pick the first day."]);
  else if (win && (d.valid_from < win.from || d.valid_from > win.to)) out.push(["valid_from", "Outside the version's travel dates."]);
  if (!ISO_DAY.test(d.valid_to)) out.push(["valid_to", "Pick the last day."]);
  else if (okFrom && d.valid_to < d.valid_from) out.push(["valid_to", "Ends before it starts."]);
  else if (win && d.valid_to > win.to) out.push(["valid_to", "After the version's last travel date."]);
  return out;
}

/** Validate the editor rows and build the PUT body; `errors` is empty when the body can be sent. With a `window`, a date
 *  outside the version's travel dates is an error of its field (the API refuses it: 422 row_outside_window). */
export function draftsToBody(drafts: PriceDraft[], window?: RowWindow): { items: PriceRowBody[]; errors: DraftError[] } {
  const items: PriceRowBody[] = [];
  const errors: DraftError[] = [];
  const win = usableWindow(window);
  drafts.forEach((d, row) => {
    const bad = (field: DraftError["field"], message: string) => errors.push({ row, field, message });
    const amount = d.amount.trim();
    const net = d.net_amount.trim();
    dateErrors(d, win).forEach(([field, message]) => bad(field, message));
    const min = PAX.test(d.pax_min.trim()) ? Number(d.pax_min) : NaN;
    const max = d.pax_max.trim() === "" ? null : PAX.test(d.pax_max.trim()) ? Number(d.pax_max) : NaN;
    if (!(min >= 1 && min <= 999)) bad("pax_min", "1 to 999.");
    if (max !== null && !(max >= 1 && max <= 999)) bad("pax_max", "1 to 999, or empty for no top.");
    else if (max !== null && min >= 1 && max < min) bad("pax_max", "Below the minimum.");
    if (amount && (!MONEY.test(amount) || Number(amount) <= 0)) bad("amount", "An amount above 0, up to 2 decimals.");
    if (net && !MONEY.test(net)) bad("net_amount", "An amount, up to 2 decimals.");
    else if (net && !amount && Number(net) <= 0) bad("net_amount", "A net cost above 0, or enter the price.");
    if (!amount && !net) bad("amount", "Enter a price, or a net cost to price it from.");
    if (d.season.trim().length > 80) bad("season", "At most 80 characters.");
    items.push({
      channel: d.channel,
      season: d.season.trim() || null,
      peak: d.peak,
      valid_from: d.valid_from,
      valid_to: d.valid_to,
      pax_min: min,
      pax_max: max,
      currency: d.currency,
      amount: amount || null,
      net_amount: net || null,
      net_currency: net ? d.net_currency : null,
      // A cost sheet row stays one only while it keeps its net cost (the API refuses a computed row without one).
      computed: d.computed && Boolean(net),
      // AA-1075: the per-type values ride along unchanged (nets only on a row that keeps its net cost).
      ...(d.pax_prices
        ? Object.fromEntries(Object.entries(d.pax_prices).filter(([k]) => net || !k.endsWith("_net_amount")))
        : {}),
    });
  });
  if (!errors.length) {
    items.forEach((a, i) => {
      for (let j = 0; j < i; j++) {
        if (overlaps(items[j], a)) {
          errors.push({ row: i, field: "row", message: `Overlaps row ${j + 1}: same channel and currency, overlapping dates and pax.` });
          break;
        }
      }
    });
  }
  return { items, errors };
}

// ── AA-1327: the list's sell-ready segments ─────────────────────────────────────────────────────────────────────
// The trip plan list opens on what Booking sells, not on what CIS has (S300 UI audit: 840 of 844 rows "Not for sale"
// were the first view). One URL key `seg`; the older keys still open their segment (`show=orphaned` from the
// tour.retired notification, `sellable=yes|no` from an old link).

export const PLAN_SEGMENTS = ["sellable", "ready", "needs_prices", "not_for_sale", "left", "all"] as const;
export type PlanSegment = (typeof PLAN_SEGMENTS)[number];
/** The segments that need the price setup read (pricing.read): a viewer without it never sees them. */
export const PRICE_SEGMENTS: readonly PlanSegment[] = ["ready", "needs_prices"];

/** The segment the URL opens (default Sellable). */
export function planSegment(get: (key: string) => string, canPrice: boolean): PlanSegment {
  const seg = get("seg") as PlanSegment;
  if (PLAN_SEGMENTS.includes(seg) && (canPrice || !PRICE_SEGMENTS.includes(seg))) return seg;
  if (get("show") === "orphaned") return "left";
  if (get("sellable") === "no") return "not_for_sale";
  return "sellable";
}

/** The list query of a segment (GET /booking/catalog/trip-plans); "left" reads the orphaned plans instead. */
export function segmentQuery(seg: PlanSegment): { sellable?: boolean; stage?: "ready_to_sell" | "needs_prices" } {
  if (seg === "sellable") return { sellable: true };
  if (seg === "not_for_sale") return { sellable: false };
  if (seg === "ready") return { stage: "ready_to_sell" };
  if (seg === "needs_prices") return { stage: "needs_prices" };
  return {};
}

/** The count of a segment from the list facets (null while unknown or not readable by the viewer). */
export function segmentCount(
  seg: PlanSegment,
  f: { total: number; sellable: number; orphaned: number; stages?: { ready_to_sell: number; needs_prices: number } } | undefined,
): number | null {
  if (!f) return null;
  if (seg === "sellable") return f.sellable;
  if (seg === "not_for_sale") return f.total - f.sellable;
  if (seg === "left") return f.orphaned;
  if (seg === "all") return f.total;
  if (!f.stages) return null;
  return seg === "ready" ? f.stages.ready_to_sell : f.stages.needs_prices;
}
