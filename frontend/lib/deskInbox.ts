// lib/deskInbox.ts — the B2B desk inbox (GET /booking/b2b-desk/inbox): the pure pieces of the Inbox tab.
//
// - One English label per kind and per next action (the tab's phrasebook translates them);
// - where each row opens (the tab or page where AA makes that move; a hold opens the Waiting for suppliers tab narrowed
//   to it only when that tab lists it, `on_gate`; the "Show test data" switch travels with a desk link);
// - how long the agency has waited ("3 h", "2 d"), and the two orders: longest wait first (the default) or the nearest
//   deadline first ("Due first"); the kind filter.
// No imports, so lib/deskInbox.test.mjs runs it under node.

export const INBOX_KINDS = [
  "quote_requested",
  "supplier_answered",
  "price_changed",
  "agency_confirmed",
  "payment_received",
  "hold_ends_soon",
] as const;
export type InboxKind = (typeof INBOX_KINDS)[number];

export type InboxAction =
  | "chase_supplier"
  | "ask_suppliers"
  | "ask_again"
  | "offer_alternative"
  | "follow_up_price"
  | "answer_line"
  | "answer_on_suppliers_tab"
  | "send_supplier_booking"
  | "issue_invoice"
  | "approve_payment"
  | "chase_suppliers_hold"
  | "remind_agency"
  | "approve_price";

/** The one English label of each kind (the filter chips and the row pill). */
export const INBOX_KIND_LABEL: Record<InboxKind, string> = {
  quote_requested: "Quote requested",
  supplier_answered: "Supplier answered",
  price_changed: "Price changed",
  agency_confirmed: "Agency confirmed",
  payment_received: "Payment received",
  hold_ends_soon: "Hold ends soon",
};

/** AA's next move, in words. */
export const INBOX_ACTION_LABEL: Record<InboxAction, string> = {
  chase_supplier: "Chase the supplier for its answer",
  ask_suppliers: "Ask the suppliers: they were never asked",
  ask_again: "Ask the DMC again: its price hold lapsed",
  offer_alternative: "Supplier declined: offer the agency another option",
  follow_up_price: "Higher price applied: follow up with the agency",
  answer_line: "Accept or decline the line",
  answer_on_suppliers_tab: "Answer through the supplier booking",
  send_supplier_booking: "Send the booking to the supplier",
  issue_invoice: "Check and issue the invoice",
  approve_payment: "Check the payment and approve it",
  chase_suppliers_hold: "Get the open supplier answers before the hold ends",
  remind_agency: "Remind the agency to confirm before the hold ends",
  approve_price: "Approve the price below the floor (a second person)",
};

/** What the link of each action opens (the page words it as "Open <place>"). */
export const INBOX_PLACE_LABEL = {
  requests: "Supplier requests",
  gate: "Waiting for suppliers",
  onRequest: "On request",
  suppliers: "Case suppliers",
  invoice: "Invoice",
  agencyBookings: "Agency bookings",
} as const;
export type InboxPlace = keyof typeof INBOX_PLACE_LABEL;

export interface InboxRow {
  key: string;
  kind: InboxKind;
  action: InboxAction;
  waiting_since: string | null;
  due_at: string | null;
  case_code: string | null;
  proposal_ref?: string | null;
  request_code: string | null;
  invoice_id: string | null;
  invoice_number: string | null;
  hold_id?: string | null;
  /** The Waiting for suppliers tab lists this row's hold. */
  on_gate?: boolean;
  /** The hold ends soon (a merged hold-ends-soon row). */
  hold_ends_soon?: boolean;
}

const enc = encodeURIComponent;

/** Where each action is done (a hold's moves: the Waiting for suppliers tab, which lists every live hold with an
 *  on-request line, ready or not; a hold without one is on no tab, see `inboxLink`). */
const PLACE_OF: Record<InboxAction, InboxPlace> = {
  chase_supplier: "requests",
  ask_suppliers: "gate",
  ask_again: "gate",
  offer_alternative: "gate",
  follow_up_price: "gate",
  chase_suppliers_hold: "gate",
  remind_agency: "gate",
  answer_line: "onRequest",
  answer_on_suppliers_tab: "suppliers",
  send_supplier_booking: "suppliers",
  issue_invoice: "invoice",
  approve_payment: "invoice",
  approve_price: "agencyBookings",
};

const HREF: Record<InboxPlace, (r: InboxRow) => string> = {
  requests: (r) => `/b2b-desk?tab=supplier-requests${r.request_code ? `&q=${enc(r.request_code)}` : ""}`,
  gate: (r) => `/b2b-desk?tab=supplier-gate&gate=all${r.hold_id ? `&hold=${enc(r.hold_id)}` : ""}`,
  onRequest: () => "/b2b-desk?tab=on-request",
  suppliers: (r) => `/cases/${enc(r.case_code ?? "")}?tab=suppliers`,
  invoice: (r) => `/agency-billing/invoices/${enc(r.invoice_number ?? r.invoice_id ?? "")}`,
  agencyBookings: () => "/agency-bookings?entry=awaiting_approval",
};

/** The places that hide test agencies unless "Show test data" is on (the link carries `test=1`). */
const TEST_AWARE: ReadonlySet<InboxPlace> = new Set(["requests", "gate", "onRequest", "agencyBookings"]);

/** The place of a row, or null when no tab lists it: a hold the Waiting for suppliers tab does not list (no line
 *  waits for a supplier) opens the Supplier requests tab searched by its reference while one of its requests is open,
 *  else nothing (the drawer says so). */
function placeOf(r: InboxRow): InboxPlace | null {
  const wanted = PLACE_OF[r.action] ?? "gate";
  if (wanted === "suppliers" && !r.case_code) return "onRequest";
  if (wanted !== "gate" || r.on_gate !== false) return wanted;
  return r.action === "chase_suppliers_hold" && r.proposal_ref ? "requests" : null;
}

/** Where AA makes the row's move: the href and which place it is (a case's Suppliers tab needs its code, else the
 *  On request tab); null when no tab lists the row's hold. `includeTest`: the desk's "Show test data" is on, so the
 *  target list shows the row of a test agency too. */
export function inboxLink(r: InboxRow, includeTest = false): { href: string; place: InboxPlace } | null {
  const place = placeOf(r);
  if (!place) return null;
  const row = place === "requests" && !r.request_code && r.proposal_ref ? { ...r, request_code: r.proposal_ref } : r;
  const href = HREF[place](row);
  if (!includeTest || !TEST_AWARE.has(place)) return { href, place };
  return { href: `${href}${href.includes("?") ? "&" : "?"}test=1`, place };
}

/** How long since `since`: minutes under an hour, hours under two days, then days; null before the clock is read. */
export function waitedFor(since: string | null, now: number): { amount: number; unit: "min" | "h" | "d" } | null {
  if (!since || !now) return null;
  const minutes = Math.max(0, Math.round((now - new Date(since).getTime()) / 60_000));
  if (minutes < 60) return { amount: minutes, unit: "min" };
  const hours = Math.round(minutes / 60);
  if (hours < 48) return { amount: hours, unit: "h" };
  return { amount: Math.round(hours / 24), unit: "d" };
}

/** The row's deadline has passed. */
export function isLate(dueAt: string | null, now: number): boolean {
  return Boolean(dueAt && now && new Date(dueAt).getTime() <= now);
}

export type InboxOrder = "waited" | "due";

const time = (v: string | null, missing: number) => (v ? new Date(v).getTime() : missing);

/** Longest wait first (the API's order), or the nearest deadline first; rows without the value go last. */
export function orderRows<T extends InboxRow>(rows: T[], order: InboxOrder): T[] {
  const first = order === "due" ? (r: T) => time(r.due_at, Infinity) : (r: T) => time(r.waiting_since, Infinity);
  const second = order === "due" ? (r: T) => time(r.waiting_since, Infinity) : (r: T) => time(r.due_at, Infinity);
  return [...rows].sort((a, b) => first(a) - first(b) || second(a) - second(b) || a.key.localeCompare(b.key));
}

/** The rows of one kind ("all": every row); "Hold ends soon" also keeps the rows of another kind whose hold ends soon
 *  (the API lists such a hold once, on that row). */
export function filterRows<T extends InboxRow>(rows: T[], kind: InboxKind | "all"): T[] {
  if (kind === "all") return rows;
  return rows.filter((r) => r.kind === kind || (kind === "hold_ends_soon" && r.hold_ends_soon === true));
}

/** A URL value of the kind filter, or "all" when it is not a kind. */
export function kindParam(value: string | null): InboxKind | "all" {
  return (INBOX_KINDS as readonly string[]).includes(value ?? "") ? (value as InboxKind) : "all";
}
