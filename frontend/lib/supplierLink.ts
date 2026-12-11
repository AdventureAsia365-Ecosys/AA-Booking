// lib/supplierLink.ts — AA-1411: the DMC's answer link page (/supplier-answer/<token>), the pure part.
//
// The page has no sign-in: the token in the address is the only key (backend app/b2b/supplier_request_links.py). The
// server page reads the page state from the Booking API (GET /booking/supplier-link/v1, token in the X-Supplier-Link
// header); the answer goes through app/api/supplier-answer/route.ts. Here: the types, the draft checks the API makes
// too (so the DMC sees a kind hint, never a 422), the answer body and which states take an answer.

export type LinkState = "open" | "answered" | "locked" | "closed" | "expired" | "unknown" | "off" | "busy";
export type LinkChoice = "confirm" | "new_price" | "decline";
export type DeclineReason = "sold_out" | "supplier_unavailable" | "other";
export const DECLINE_REASONS: readonly DeclineReason[] = ["supplier_unavailable", "sold_out", "other"];

export interface LinkItem {
  description: string;
  service_date: string;
  nights: number;
  quantity: number;
  pax: number;
  net_amount: string | null;
  net_currency: string | null;
}

export interface LinkPage {
  state: LinkState;
  language: "en" | "vi";
  request: {
    code: string;
    supplier_name: string;
    due_at?: string | null;
    time_zone?: string | null;
    items?: LinkItem[];
    net_total?: string | null;
    net_currency?: string | null;
  } | null;
  answer: {
    outcome: "confirmed" | "confirmed_new_net" | "declined";
    supplier_ref: string | null;
    new_net_amount: string | null;
    new_net_currency: string | null;
    decline_code: string | null;
    price_hold_hours: number | null;
    note: string | null;
    answered_at: string | null;
    via: "link" | "desk";
  } | null;
  version: string;
  needs_price_hold: boolean;
  can_confirm_as_asked: boolean;
  currencies: string[];
  /** After an answer: "saved", "stale" (a newer answer was already saved), or why the change was not taken. */
  result: string | null;
}

export interface LinkDraft {
  choice: LinkChoice | null;
  amount: string;
  currency: string;
  holdHours: string;
  reference: string;
  reason: DeclineReason;
  note: string;
}

/** The answer link token: 32 random bytes as URL-safe text (43 characters). */
export const TOKEN_RE = /^[A-Za-z0-9_-]{43}$/;
const AMOUNT = /^\d{1,14}(\.\d{1,2})?$/;
const HOURS = /^\d{1,3}$/;
/** The API's bounds (backend LinkAnswerIn / bk-096): a note of 500 characters, a reference of 100, 1-720 hours. */
export const NOTE_MAX = 500;
export const REFERENCE_MAX = 100;
export const HOLD_MAX = 720;

/** The states where the page offers the three answers. */
export function takesAnswer(state: LinkState): boolean {
  return state === "open" || state === "answered";
}

/** A new draft: the currency the request was priced in (else the first offered). */
export function emptyDraft(page: LinkPage): LinkDraft {
  const currency = page.request?.net_currency ?? page.currencies[0] ?? "";
  return { choice: null, amount: "", currency, holdHours: "", reference: "", reason: "supplier_unavailable", note: "" };
}

type DraftProblem = "choose" | "amount" | "zero" | "currency" | "hold" | "note" | "reference";

/** What a new price still lacks: the amount (above 0: no price is a decline, the API refuses 0 too), the currency,
 * the hours held when the contract states none. */
function priceProblem(d: LinkDraft, page: LinkPage): DraftProblem | null {
  if (!AMOUNT.test(d.amount.trim())) return "amount";
  if (Number(d.amount.trim()) <= 0) return "zero";
  if (!/^[A-Za-z]{3}$/.test(d.currency)) return "currency";
  if (!page.needs_price_hold) return null;
  const h = d.holdHours.trim();
  return HOURS.test(h) && Number(h) >= 1 && Number(h) <= HOLD_MAX ? null : "hold";
}

/** What still keeps the draft from being sent (a message key of the page), or null when it can go. */
export function draftProblem(d: LinkDraft, page: LinkPage): DraftProblem | null {
  if (!d.choice) return "choose";
  if (d.note.trim().length > NOTE_MAX) return "note";
  if (d.reference.trim().length > REFERENCE_MAX) return "reference";
  return d.choice === "new_price" ? priceProblem(d, page) : null;
}

/** The body of POST /booking/supplier-link/v1/answer (no token: the route puts it in the header). */
export function answerBody(d: LinkDraft, page: LinkPage): Record<string, unknown> {
  const body: Record<string, unknown> = { choice: d.choice, version: page.version };
  const note = d.note.trim();
  const reference = d.reference.trim();
  if (note) body.note = note;
  if (reference && d.choice !== "decline") body.supplier_ref = reference;
  if (d.choice === "decline") body.decline_reason = d.reason;
  if (d.choice === "new_price") {
    body.new_net_amount = d.amount.trim();
    body.new_net_currency = d.currency.toUpperCase();
    const h = d.holdHours.trim();
    if (h) body.price_hold_hours = Number(h);
  }
  return body;
}

/** The choices the page shows: "Confirm" as asked only while the new price is not already with the client. */
export function choicesFor(page: LinkPage): LinkChoice[] {
  return page.can_confirm_as_asked ? ["confirm", "new_price", "decline"] : ["new_price", "decline"];
}
