// lib/supplierAnswers.ts
// S309 UAT (Today KPI parity, root ADR 0025: a tile equals the total of the list it opens) — the "Supplier answers
// pending" tile of the Today page and the list it opens share one definition here:
//   the tile   GET /booking/supplier-bookings/summary  → `requested` (supplier bookings asked, no answer yet, open cases)
//   the list   GET /booking/supplier-bookings?status=requested&open_case=true  → `total` (the same rows, backend
//              app/ops/supplier_bookings.py OPEN_CASE_SQL)
// The tile linked to the trip cases in Confirmed / Supplier confirming before (0 on the tile, 9 on the list). Pure
// (no imports), so lib/supplierAnswers.test.mjs runs it under node --test.

/** The URL parameter of the Suppliers page that shows the list ("/suppliers?bookings=requested"). */
export const SUPPLIER_ANSWERS_PARAM = "bookings";
export const SUPPLIER_ANSWERS_VALUE = "requested";

/** Where the tile goes: the Suppliers page with the waiting bookings of every supplier in view. */
export const SUPPLIER_ANSWERS_HREF = `/suppliers?${SUPPLIER_ANSWERS_PARAM}=${SUPPLIER_ANSWERS_VALUE}`;

/** The tile needs both reads: the bookings (ops.read) and the Suppliers page its link opens (supply.read). */
export const SUPPLIER_ANSWERS_PERMS: readonly string[] = ["ops.read", "supply.read"];

/** True when the Suppliers page should show the list (its URL parameter). */
export function showsSupplierAnswers(value: string | null | undefined): boolean {
  return value === SUPPLIER_ANSWERS_VALUE;
}

/** The list read: the rows the tile counts, one page of them. */
export function supplierAnswersQuery(page: { limit: number; offset: number }): {
  status: "requested";
  open_case: true;
  limit: number;
  offset: number;
} {
  return { status: "requested", open_case: true, limit: page.limit, offset: page.offset };
}

/** True when a booking was asked longer ago than the supplier_answer_days policy (the summary's `overdue` rule). */
export function answerLate(requestedAt: string | null | undefined, answerDays: number | undefined, now: number): boolean {
  if (!requestedAt || answerDays === undefined) return false;
  const at = Date.parse(requestedAt);
  return !Number.isNaN(at) && at < now - answerDays * 86_400_000;
}
