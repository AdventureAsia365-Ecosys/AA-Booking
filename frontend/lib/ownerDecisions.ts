// lib/ownerDecisions.ts
// AA-1394 (root ADR 0025 decision 5, Note S308) — the pure part of the business owner's "Only you decide" band on the
// Today page: queue titles, which drawer a decision opens, how long it has waited and how many more the list holds.
// Kept free of React and of path aliases, so Node's test runner loads it as it is (lib/ownerDecisions.test.mjs).

/** The queue keys of GET /booking/today/owner `decide`, in the API's order (lib/api/ownerToday.ts). */
export const QUEUE_TITLES: Record<string, string> = {
  supplier_bills_to_pay: "Supplier payouts to make",
  supplier_bills_to_approve: "Supplier bills to approve",
  supplier_bank_to_approve: "Supplier bank-detail changes",
  terms_clauses_to_approve: "Agency terms to approve",
  agency_prices_to_approve: "Agency prices to approve",
  billing_changes_to_approve: "Billing-detail changes to approve",
};

/** The drawer a decision opens: the bill (approve or pay), the supplier's bank accounts, or the price / clause card. */
export type DrawerKind = "bill" | "bank" | "price" | "clause";

export function drawerOf(kind: string): DrawerKind {
  if (kind === "bill_pay" || kind === "bill_approve") return "bill";
  if (kind === "bank") return "bank";
  if (kind === "terms_clause") return "clause";
  return "price";
}

const DAY_MS = 86_400_000;

/** Whole days waited since `since` (0 on the day itself), or null without a time. */
export function waitedDays(since: string | null | undefined, now: number): number | null {
  const at = Date.parse(since ?? "");
  if (Number.isNaN(at)) return null;
  return Math.max(0, Math.floor((now - at) / DAY_MS));
}

/** How many of the queue the band does not list by name (the "Open all" link says so). */
export function moreInQueue(queue: { count: number | null; items: readonly unknown[] }): number {
  return Math.max(0, (queue.count ?? 0) - queue.items.length);
}

/** The number the band shows next to its title: what waits on her (counted queues only). */
export function waitingTotal(queues: readonly { available: boolean; count: number | null }[]): number {
  return queues.reduce((t, q) => t + (q.available && q.count ? q.count : 0), 0);
}

/** The Today page asks for the business owner's preview with `?view=owner` (tech lead only; the API decides). */
export function wantsOwnerPreview(search: { get(name: string): string | null } | null | undefined): boolean {
  return search?.get("view") === "owner";
}

/** AA-1394: the URL value of the Terms clauses filter the owner's "Open all N" link sets (`?clauses=to_approve`). */
export const CLAUSES_TO_APPROVE = "to_approve";

/** The clauses the business owner's terms queue counts (backend owner_today/decide.py CLAUSES_SQL): drafts last edited
 *  by someone else (she never approves her own edit), so the filtered list total equals the queue's "Open all N". */
export function clausesToApprove<T extends { status: string; updated_by: string }>(items: readonly T[], me: string): T[] {
  return items.filter((c) => c.status === "draft" && c.updated_by !== me);
}
