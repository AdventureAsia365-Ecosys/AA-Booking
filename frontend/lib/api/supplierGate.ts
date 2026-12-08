// lib/api/supplierGate.ts
// AA-1358 — typed calls for the holds that wait for their suppliers (backend routers/supplier_gate.py,
// app/b2b/gate_desk.py). Read b2b_desk.read, write b2b_desk.write.
//
//   GET  /booking/b2b-desk/supplier-gate?blocked=true|false   live agency holds with a line that needs a supplier's yes
//   POST /booking/b2b-desk/supplier-gate/{hold_id}/ask        ask the suppliers of a hold whose quote never asked
//
// AA confirms an agency booking only once every supplier of it confirmed (Jira PR-33 step 3 to 4); until then the
// agency's confirm is refused with the open lines.
//
// Labels (S303 polish): a line's `title` is what it is (the CIS tour title, "hotel · room type" or the service title,
// as the trip case shows it), with its `service_date` and `nights` (rooms, services) or `days` (a tour); a hold's
// `title` is its first tour line's (else its first line's), with `start_date` / `end_date`. `line_ref` and
// `proposal_ref` are the agency's own keys (a CRM id): secondary text only (lib/gateLabels.ts shortRef).
//
// AA-1359: `final_quote` is the hold's final quote from the suppliers' confirmed nets (null when the price never
// changed); it applies at once, lower or higher (business owner decision D4b = C), and the agency is told.
// AA-1355 (root ADR 0024 decisions 7c and 12, bk-089): `hold_kept_until` is the time the agency's hold at the final
// price runs until (the hold-after-change hours of Pricing > Policy, never past the DMC's stated price hold) and
// `hold_kept_by` which rule set it; both null for a final quote made before bk-089. A new-net request says how its
// DMC price hold stands, counted from its answer (`price_hold`: held until `price_hold_until`, lapsed, or not
// stated); a line whose DMC price hold lapsed blocks the confirm (`price_hold_lapsed`: withdraw the request and ask
// again); `dmc_not_stated` counts the new-net requests whose DMC stated no price hold.

import { bkGet, bkSend } from "./client";
import type { IsoDate, IsoDateTime } from "./types";
import type { SupplierRequestStatus } from "./supplierRequests";

export type GateBasis = "contract" | "supplier" | "departure" | "unaskable";
export type GateState = "waiting" | "confirmed" | "price_changed" | "declined" | "not_requested";

export interface GateRequest {
  code: string;
  status: SupplierRequestStatus;
  due_at: IsoDateTime;
  supplier_name: string;
  price_hold?: GatePriceHold | null;
  price_hold_until?: IsoDateTime | null;
}

/** AA-1355: how a new-net request's DMC price hold stands now. */
export type GatePriceHold = "held" | "lapsed" | "not_stated";

export interface GateLine {
  line_ref: string;
  title: string | null;
  service_date: IsoDate | null;
  nights: number | null;
  days: number | null;
  basis: GateBasis;
  supplier_state: GateState | null;
  due_at: IsoDateTime | null;
  blocking: boolean;
  price_hold_lapsed?: boolean;
  requests: GateRequest[];
}

/** AA-1359: the hold's quote priced again from its suppliers' confirmed nets (same margin; staff see both totals). */
export interface GateFinalQuote {
  status: "applied";
  direction: "lower" | "higher" | "unchanged";
  currency: string;
  provisional_total: string;
  final_total: string;
  hold_kept_until?: IsoDateTime | null;
  hold_kept_by?: GateKeptBy | null;
  dmc_not_stated?: number | null;
}

/** AA-1355: which rule set the hold kept at the final price (the agency hours, the hold's own later end, the DMC's
 * stated price hold, or the first departure start). */
export type GateKeptBy = "agency" | "hold" | "dmc" | "departure";

export interface GateHold {
  hold_id: string;
  quote_id: string;
  partner_id: string;
  agency_name: string | null;
  proposal_ref: string;
  title: string | null;
  start_date: IsoDate | null;
  end_date: IsoDate | null;
  expires_at: IsoDateTime;
  ready: boolean;
  lines: GateLine[];
  final_quote?: GateFinalQuote | null;
}

export const supplierGateApi = {
  list: (blocked: boolean, includeTest = false) =>
    // AA-1355: time_zone = the ops time zone the desk shows hold ends in (setting b2b_ops_timezone).
    bkGet<{ items: GateHold[]; time_zone?: string | null }>("b2b-desk/supplier-gate", { blocked: String(blocked), include_test: includeTest }),
  ask: (holdId: string) => bkSend<GateHold>(`b2b-desk/supplier-gate/${encodeURIComponent(holdId)}/ask`),
};
