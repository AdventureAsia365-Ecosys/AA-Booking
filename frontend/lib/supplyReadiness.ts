// lib/supplyReadiness.ts — the readiness rules of the supply records (UI audit S300 P3-B08; root docs/audits/
// 2026-12-01-S300-uiux-advisory/full/README.md §3.2). Pure, so a node test pins them (lib/supplyReadiness.test.mjs);
// the pages turn the codes into words in the UI language.
//
// - Supplier 360 strip (AA-1324): contract in force, rates in force today, bank account, supplier bookings to send.
//   Inputs are the supplier detail's `contract_counts` and `readiness` (GET /booking/suppliers/{ref}) and the end dates
//   of this supplier's contracts that end within the Pricing > Policy window (GET /booking/contracts/expiring): the
//   only "ends soon" threshold is that policy value, never a number here (lesson S289).
// - Sellable (AA-1325, AA-1326): a hotel or a service sells when it is active (a service: and its supplier), a hotel
//   has an active room type, and at least one rate is in force today (the list's `rates_in_force`, backend app/supply/records.py RATE_IN_FORCE_TODAY: a
//   published contract and the rate both cover today). An add-on offer sells when it is published and the API lists
//   nothing missing (backend app/supply/addons.py `missing`).

export type ReadinessState = "ok" | "warn" | "missing";

/** One item of the strip: `code` names the sentence, `n` / `date` fill it. */
export interface ReadinessItem {
  key: "contract" | "rates" | "bank" | "bookings";
  state: ReadinessState;
  code: string;
  n?: number;
  date?: string;
}

export interface SupplierReadinessFacts {
  rates_in_force: number;
  /** The last day an in-force contract covers; null with none in force or with an open-ended one (`covered_open`). */
  covered_until: string | null;
  covered_open: boolean;
  bookings_to_send: number;
  /** Null for a caller who may not list the bank accounts (AA-1393): the strip then has no bank item. */
  bank: { approved: boolean; pending: boolean } | null;
}

export interface SupplierReadinessInput {
  contract_counts: { total: number; drafts: number; in_force: number };
  /** Absent while an older API answers: the strip then shows the contract item only. */
  readiness?: SupplierReadinessFacts | null;
}

/** The strip's items, in reading order. `expiringEnds`: end dates (YYYY-MM-DD) of this supplier's contracts that end
 * within the policy window; `undefined` while that list loads (no warning yet). */
export function supplierReadiness(s: SupplierReadinessInput, expiringEnds?: readonly string[]): ReadinessItem[] {
  const r = s.readiness ?? null;
  const items: ReadinessItem[] = [contractItem(s.contract_counts, r, expiringEnds)];
  if (!r) return items;
  items.push(
    r.rates_in_force > 0
      ? { key: "rates", state: "ok", code: "rates_in_force", n: r.rates_in_force }
      : { key: "rates", state: "missing", code: "no_rate" },
  );
  if (r.bank) items.push(bankItem(r.bank));
  items.push(
    r.bookings_to_send > 0
      ? { key: "bookings", state: "warn", code: "to_send", n: r.bookings_to_send }
      : { key: "bookings", state: "ok", code: "nothing_to_send" },
  );
  return items;
}

function contractItem(
  counts: SupplierReadinessInput["contract_counts"],
  r: SupplierReadinessFacts | null,
  expiringEnds?: readonly string[],
): ReadinessItem {
  if (counts.in_force === 0) {
    return counts.drafts > 0
      ? { key: "contract", state: "warn", code: "draft_waits", n: counts.drafts }
      : { key: "contract", state: "missing", code: "no_contract" };
  }
  if (!r) return { key: "contract", state: "ok", code: "in_force", n: counts.in_force };
  return coverItem(r, counts.in_force, expiringEnds);
}

/** An in-force contract: open-ended, ending inside the policy window (the expiring list), or covered until a day. */
function coverItem(r: SupplierReadinessFacts, inForce: number, expiringEnds?: readonly string[]): ReadinessItem {
  if (r.covered_open) return { key: "contract", state: "ok", code: "open_ended", n: inForce };
  const until = r.covered_until ?? undefined;
  if (until && expiringEnds?.includes(until)) return { key: "contract", state: "warn", code: "ends_soon", date: until };
  return { key: "contract", state: "ok", code: until ? "covered_until" : "in_force", date: until, n: inForce };
}

function bankItem(bank: { approved: boolean; pending: boolean }): ReadinessItem {
  if (bank.approved) {
    return bank.pending
      ? { key: "bank", state: "warn", code: "bank_change_waits" }
      : { key: "bank", state: "ok", code: "bank_approved" };
  }
  return bank.pending ? { key: "bank", state: "warn", code: "bank_waits" } : { key: "bank", state: "missing", code: "no_bank" };
}

/** The worst state of a strip (the strip's own summary). */
export function worstState(items: readonly ReadinessItem[]): ReadinessState {
  if (items.some((i) => i.state === "missing")) return "missing";
  if (items.some((i) => i.state === "warn")) return "warn";
  return "ok";
}

export type NotSellableReason = "inactive" | "supplier_inactive" | "no_rate" | "no_room_type";

export interface SellableRecord {
  status: string;
  /** Services: the supplier's status. Left out for hotels: a hotel is sold by several DMCs (AA-1153), its
   * `supplier_status` is only the first one's, and a rate in force already needs a live supplier contract. */
  supplier_status?: string;
  rates_in_force: number;
  /** Hotels only: active room types (rates hang off a room type). */
  room_type_count?: number;
}

/** Whether a hotel or a service can be sold today, and why not. */
export function recordSellable(r: SellableRecord): { sellable: boolean; reasons: NotSellableReason[] } {
  const reasons: NotSellableReason[] = [];
  if (r.status !== "active") reasons.push("inactive");
  if (r.supplier_status !== undefined && r.supplier_status !== "active") reasons.push("supplier_inactive");
  if (r.room_type_count === 0) reasons.push("no_room_type");
  if (r.rates_in_force <= 0) reasons.push("no_rate");
  return { sellable: reasons.length === 0, reasons };
}

export interface SellableOffer {
  status: string;
  missing: readonly string[];
}

/** Whether an add-on offer sells (published, nothing missing), and why not: `draft` / `retired` first, then the API's
 * `missing` codes (no_place, no_price, service_inactive, supplier_inactive, no_content). */
export function offerSellable(o: SellableOffer): { sellable: boolean; reasons: string[] } {
  const reasons = [...(o.status === "published" ? [] : [o.status]), ...o.missing];
  return { sellable: reasons.length === 0, reasons };
}
