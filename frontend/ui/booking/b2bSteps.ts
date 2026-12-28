// ui/booking/b2bSteps.ts — AA-1319: the progress of a sold B2B trip case (B2bProgress.tsx). An agency booking starts at
// `confirmed`: it has no inquiry and no proposal step. Pure and import-free (b2bSteps.test.mjs).

export type B2bStepKey = "agency" | "suppliers" | "ready" | "on_trip" | "completed";
/** `open`: a supplier step that is not done although the trip moved past it (supply reopened). */
export type B2bStepState = "done" | "current" | "open" | "future";

export interface B2bStep {
  key: B2bStepKey;
  state: B2bStepState;
  /** Supplier step only: booked items of the items to book. */
  count?: { booked: number; total: number };
}

interface Supply {
  state: string;
  items_to_book: number;
  items_booked: number;
  live: number;
}

const STATUSES = ["confirmed", "supplier_confirming", "pre_departure", "on_trip", "completed"];
const KEYS: readonly B2bStepKey[] = ["agency", "suppliers", "ready", "on_trip", "completed"];

/** The step the case stands on: before pre_departure it follows the suppliers. */
function position(status: string, supplied: boolean): number {
  if (status === "completed") return KEYS.length;
  if (status === "on_trip") return 3;
  return supplied || status === "pre_departure" ? 2 : 1;
}

/** Booked of the supplier lines, for the supplier step and the Suppliers tab. `items_booked` leaves out a booking with no
 *  item behind it (a hand-priced tour, a booking added by hand), so a `booked` supply counts n/n: every line is confirmed. */
export function supplierCount(supply: Supply | null | undefined): B2bStep["count"] {
  const total = supply ? Math.max(supply.items_to_book, supply.live) : 0;
  if (!supply || total === 0) return undefined;
  return { booked: supply.state === "booked" ? total : Math.min(supply.items_booked, total), total };
}

/** The five steps, or null for a case the shared Stepper shows (B2C history, a B2B case in another status). */
export function b2bSteps(channel: string, status: string, supply: Supply | null | undefined): B2bStep[] | null {
  if (channel !== "b2b" || !STATUSES.includes(status)) return null;
  const supplied = supply?.state === "booked" || supply?.state === "none";
  const at = position(status, supplied);
  return KEYS.map((key, i) => {
    const reached: B2bStepState = i < at ? "done" : i === at ? "current" : "future";
    if (key !== "suppliers") return { key, state: reached };
    return { key, state: reached === "done" && !supplied ? "open" : reached, count: supplierCount(supply) };
  });
}
