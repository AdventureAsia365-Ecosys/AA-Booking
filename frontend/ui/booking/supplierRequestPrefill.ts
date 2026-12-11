// ui/booking/supplierRequestPrefill.ts — the supplier request answer behind a supplier booking (Suppliers tab).
// When the DMC said yes to the supplier request, the desk recorded its booking ref there; the API returns that answer
// on the booking (`request_answer`). Confirming a *requested* booking offers that ref in the box, with a line saying
// where it came from; staff still check it against the DMC's reply to the booking request or PO and click Confirm on
// each booking (the request's yes is a provisional hold, not the booking). A live booking without a net is flagged:
// "Create orders" skips it. Pure: the tab translates the message keys it returns.

export interface RequestAnswer {
  code: string;
  supplier_ref: string | null;
  answered_at: string | null;
  answered_by: { id: string; name: string | null } | null;
  status: "confirmed" | "confirmed_new_net";
  net_amount: string | null;
  net_currency: string | null;
}

export interface PrefillInput {
  status: string;
  request_answer?: RequestAnswer | null;
}

/** The ref to put in the confirm box: the request's ref, only for a requested booking ("" otherwise). */
export function prefillRef(b: PrefillInput): string {
  if (b.status !== "requested") return "";
  return b.request_answer?.supplier_ref?.trim() ?? "";
}

/** Whether the ref in the box is still the one the request gave (the API records the same as `ref_source`). */
export function refKept(typed: string, b: PrefillInput): boolean {
  const offered = prefillRef(b);
  return offered !== "" && typed.trim() === offered;
}

/** Who recorded the supplier's answer, for the net source line (name, else the id, else nothing). */
export function answeredBy(a: RequestAnswer | null | undefined): string | null {
  if (!a?.answered_by) return null;
  return a.answered_by.name || a.answered_by.id;
}

export type NetFlag = "Enter the net before the PO" | "Enter the net before the supplier bill" | null;

/** The flag of a live booking without a net: a pending one is skipped by "Create orders" (no PO line). */
export function netFlag(b: { status: string; net_missing?: boolean }): NetFlag {
  if (!b.net_missing) return null;
  if (b.status === "pending") return "Enter the net before the PO";
  if (b.status === "requested") return "Enter the net before the supplier bill";
  return null;
}
