// lib/deskInbox.ts — the B2B desk inbox (GET /booking/b2b-desk/inbox): the pure pieces of the Inbox tab.
//
// - One English label per kind and per next action (the tab's phrasebook translates them);
// - where each row opens (the tab or page where AA makes that move);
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
  | "remind_agency";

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
};

/** What the link of each action opens (the page words it as "Open <place>"). */
export const INBOX_PLACE_LABEL = {
  requests: "Supplier requests",
  gate: "Waiting for suppliers",
  onRequest: "On request",
  suppliers: "Case suppliers",
  invoice: "Invoice",
} as const;
export type InboxPlace = keyof typeof INBOX_PLACE_LABEL;

export interface InboxRow {
  key: string;
  kind: InboxKind;
  action: InboxAction;
  waiting_since: string | null;
  due_at: string | null;
  case_code: string | null;
  request_code: string | null;
  invoice_id: string | null;
  invoice_number: string | null;
}

const enc = encodeURIComponent;

/** Where each action is done (a hold's moves: the Waiting for suppliers tab, which lists every live hold with an
 *  on-request line, ready or not). */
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
};

const HREF: Record<InboxPlace, (r: InboxRow) => string> = {
  requests: (r) => `/b2b-desk?tab=supplier-requests${r.request_code ? `&q=${enc(r.request_code)}` : ""}`,
  gate: () => "/b2b-desk?tab=supplier-gate&gate=all",
  onRequest: () => "/b2b-desk?tab=on-request",
  suppliers: (r) => `/cases/${enc(r.case_code ?? "")}?tab=suppliers`,
  invoice: (r) => `/agency-billing/invoices/${enc(r.invoice_number ?? r.invoice_id ?? "")}`,
};

/** Where AA makes the row's move: the href and which place it is (a case's Suppliers tab needs its code, else the
 *  On request tab). */
export function inboxLink(r: InboxRow): { href: string; place: InboxPlace } {
  const wanted = PLACE_OF[r.action] ?? "gate";
  const place: InboxPlace = wanted === "suppliers" && !r.case_code ? "onRequest" : wanted;
  return { href: HREF[place](r), place };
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

/** The rows of one kind ("all": every row). */
export function filterRows<T extends InboxRow>(rows: T[], kind: InboxKind | "all"): T[] {
  return kind === "all" ? rows : rows.filter((r) => r.kind === kind);
}

/** A URL value of the kind filter, or "all" when it is not a kind. */
export function kindParam(value: string | null): InboxKind | "all" {
  return (INBOX_KINDS as readonly string[]).includes(value ?? "") ? (value as InboxKind) : "all";
}
