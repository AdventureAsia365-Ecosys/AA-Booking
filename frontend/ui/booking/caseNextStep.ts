// ui/booking/caseNextStep.ts — AA-1319: the one next step of a sold B2B trip case, for the case workspace header
// (app/(staff)/cases/[code]/CaseNextStep.tsx), and why "Generate from approved version" cannot run. Pure and import-free:
// caseNextStep.test.mjs runs it in Node. The first rule that counts something wins; a rule the reader has no permission
// for still wins and is shown as a sentence without a button, so nobody is told "nothing waits" while something does.

export type StepKind = "create" | "request" | "desk" | "answers" | "blockers" | "reconfirm" | "close" | "none";
/** Where the step is done: the case's Suppliers tab or the on-request list of the B2B desk. */
export type StepTarget = "suppliers" | "desk";

export interface NextStep {
  kind: StepKind;
  /** How many bookings, items or answers the step covers (1 for the close, 0 for "none"). */
  count: number;
  target: StepTarget | null;
  /** The reader may do it: the header offers a button. */
  allowed: boolean;
}

export interface NextStepInput {
  channel: string;
  status: string;
  /** null while loading, or when the read failed. */
  supply: {
    items: readonly { status: string }[];
    unbooked_items: readonly { bookable: boolean; skip_reason: string | null }[];
  } | null;
  readiness: {
    blockers: readonly { kind: string }[];
    reconfirm: { open: boolean; missing: readonly unknown[] };
  } | null;
  close: { closed: boolean } | null;
  can: (permission: string) => boolean;
}

/** The B2B statuses between the sale and the end of the trip. */
const SOLD = ["confirmed", "supplier_confirming", "pre_departure", "on_trip"];
const CLOSE_PERMISSIONS = ["trip_case.approve_close", "profit.read"];

/** Which reads the step needs: none for a reader without ops.read, for B2C, and for a status without a step. */
export function nextStepReads(o: Pick<NextStepInput, "channel" | "status" | "can">): "supply" | "close" | null {
  if (o.channel !== "b2b" || !o.can("ops.read")) return null;
  if (SOLD.includes(o.status)) return "supply";
  return o.status === "completed" && CLOSE_PERMISSIONS.every(o.can) ? "close" : null;
}

interface Facts {
  supply: NonNullable<NextStepInput["supply"]>;
  readiness: NonNullable<NextStepInput["readiness"]>;
}
interface Rule {
  kind: StepKind;
  target: StepTarget;
  permission: string;
  count: (f: Facts) => number;
}

const inStatus = (f: Facts, status: string) => f.supply.items.filter((b) => b.status === status).length;
const blockers = (f: Facts, desk: boolean) => f.readiness.blockers.filter((b) => (b.kind === "desk_open") === desk).length;

const RULES: readonly Rule[] = [
  { kind: "create", target: "suppliers", permission: "ops.write", count: (f) => f.supply.unbooked_items.filter((i) => i.bookable).length },
  { kind: "request", target: "suppliers", permission: "ops.write", count: (f) => inStatus(f, "pending") },
  {
    kind: "desk",
    target: "desk",
    permission: "b2b_desk.write",
    // The same agency line can be both a waiting component and a blocker: never added up.
    count: (f) => blockers(f, true) || Number(f.supply.unbooked_items.some((i) => i.skip_reason === "line_not_confirmed")),
  },
  { kind: "answers", target: "suppliers", permission: "ops.write", count: (f) => inStatus(f, "requested") },
  { kind: "blockers", target: "suppliers", permission: "ops.write", count: (f) => blockers(f, false) },
  {
    kind: "reconfirm",
    target: "suppliers",
    permission: "ops.write",
    count: (f) => (f.readiness.reconfirm.open ? f.readiness.reconfirm.missing.length : 0),
  },
];

/** The next step, or null when there is none to show (not a sold B2B case, no permission to read, still loading, a
 *  failed read, a closed trip). "none" only when every read answered and nothing waits. */
export function caseNextStep(o: NextStepInput): NextStep | null {
  const reads = nextStepReads(o);
  if (reads === "close") return o.close?.closed === false ? { kind: "close", count: 1, target: "suppliers", allowed: true } : null;
  if (reads === null || !o.supply || !o.readiness) return null;
  const facts: Facts = { supply: o.supply, readiness: o.readiness };
  for (const r of RULES) {
    const count = r.count(facts);
    if (count > 0) return { kind: r.kind, count, target: r.target, allowed: o.can(r.permission) };
  }
  return { kind: "none", count: 0, target: null, allowed: false };
}

// An item with one of these reasons needs no (further) supplier booking.
const NEEDS_NONE = ["booked", "waived", "b2b_line_closed"];

/** Why "Generate from approved version" has nothing to do; null when it can run or the bookings are not read yet. */
export function generateBlockedReason(
  items: readonly { bookable: boolean; skip_reason: string | null }[] | undefined,
): "all_booked" | "see_reasons" | null {
  if (!items || items.some((i) => i.bookable)) return null;
  return items.every((i) => NEEDS_NONE.includes(i.skip_reason ?? "")) ? "all_booked" : "see_reasons";
}
