// ui/booking/proposePricing.ts
// AA-1241 (S300 UI audit P2-08, decision D4) — the pure rules behind the one maker-checker style of Pricing: the
// preview of a proposed rule against the rule in force, and the pending rows of a rules / FX / cancellation-fee table
// as kit PendingBand items. The pages (rules/_parts/PolicyDrawers.tsx, _shared/CloseRow.tsx) render them.
//
// Import-free on purpose: proposePricing.test.mjs loads this file with Node's type stripping (`npm run test:unit`).

/** The longest reason the Booking pricing APIs take (backend app/pricing/policy.py MAX_REASON, a technical constant:
 *  the bk-058 CHECK, 1 to 300 characters). Every reason field of a Pricing proposal or decision passes it, so the kit
 *  confirm never accepts text the API answers with 422. */
export const REASON_MAX = 300;

/** "18" -> "18%" for a preview; the typed text as it is when it is not a number yet. */
export function typedPct(text: string): string {
  const v = text.trim();
  return v && Number.isFinite(Number(v)) ? `${Number(v)}%` : v;
}

type RuleLike = { channel: string; status: string };

/** The rule in force for a channel: the row the API marks in_force (it computes the status for the pricing day). */
export function ruleInForce<T extends RuleLike>(rows: T[], channel: string): T | undefined {
  return rows.find((r) => r.channel === channel && r.status === "in_force");
}

type RuleValues = { target_margin: string; floor_margin: string; peak_uplift_pts: string; card_fee_pct: string; valid_from: string };
type RuleForm = { target: string; floor: string; peak: string; card: string; valid_from: string };

/** The before / after of a proposed rule for the kit ChangeDiff: the rule in force (none = a channel's first rule)
 *  shown through `pct` ("0.1800" -> "18%"), and the form as typed. */
export function rulePreview(inForce: RuleValues | undefined, form: RuleForm, pct: (fraction: string) => string) {
  const before = inForce
    ? {
        target_margin: pct(inForce.target_margin), floor_margin: pct(inForce.floor_margin),
        peak_uplift_pts: pct(inForce.peak_uplift_pts), card_fee_pct: pct(inForce.card_fee_pct), valid_from: inForce.valid_from,
      }
    : null;
  const after = {
    target_margin: typedPct(form.target), floor_margin: typedPct(form.floor), peak_uplift_pts: typedPct(form.peak),
    card_fee_pct: typedPct(form.card), valid_from: form.valid_from,
  };
  return { before, after };
}

type ClosableLike = {
  id: string;
  status: string;
  created_by: { id: string; name: string | null } | null;
  created_at: string;
  can_approve: boolean;
  can_reject: boolean;
  can_withdraw: boolean;
  day_passed: boolean;
};

/** One PendingBand row (the kit PendingItem with a text title). */
export type PendingRow = {
  id: string;
  title: string;
  by: string | null;
  at: string | null;
  mine: boolean;
  canApprove: boolean;
  canReject?: boolean;
  selfApprove?: boolean;
  reason?: string | null;
};

type Who = { id: string; name: string | null } | null | undefined;
const nameOf = (p: Who): string | null => (p ? (p.name ?? p.id) : null);

/** The pending rows of one kind as PendingBand items; `what` names a row ("EUR rate from 2026-11-20"). The API's two
 *  flags stay apart: a row past its day can no longer be approved (can_approve false, 409 effective_date_passed) but the
 *  second person may still reject it (can_reject), so the band offers Reject only and the title says why
 *  (`dayPassed`); the maker withdraws it (can_withdraw). */
export function pendingItems<T extends ClosableLike>(rows: T[], what: (row: T) => string, dayPassed: string): PendingRow[] {
  return rows
    .filter((r) => r.status === "pending")
    .map((r) => ({
      id: r.id,
      title: r.day_passed ? `${what(r)} (${dayPassed})` : what(r),
      by: nameOf(r.created_by),
      at: r.created_at,
      mine: r.can_withdraw,
      canApprove: r.can_approve,
      canReject: r.can_reject,
    }));
}

type ApprovableLike = {
  id: string;
  status: string;
  created_by: { id: string; name: string | null } | null;
  created_at: string;
  can_approve: boolean;
  self_approval?: boolean;
  note?: string | null;
};

/** The pending rows of an approve-only table (agency tier discounts, rate cards, assortment rules: no reject or withdraw
 *  route) as PendingBand items. `me` is the signed-in staff id. The business owner's own row that the API lets her
 *  approve (`self_approval`, AA-1189: flagged) is offered as "Approve (self)"; anyone else's own row waits. */
export function approvableItems<T extends ApprovableLike>(rows: T[], what: (row: T) => string, me: string | undefined): PendingRow[] {
  return rows
    .filter((r) => r.status === "pending")
    .map((r) => {
      const self = !!r.self_approval;
      return {
        id: r.id,
        title: what(r),
        by: nameOf(r.created_by),
        at: r.created_at,
        mine: self || (!!me && r.created_by?.id === me),
        canApprove: r.can_approve,
        canReject: false,
        selfApprove: self && r.can_approve,
        reason: r.note ?? null,
      };
    });
}

type ChangeLike = {
  id: string;
  state: string;
  created_by: { id: string; name: string | null };
  created_at?: string | null;
  end_requested_by: { id: string; name: string | null } | null;
  end_requested_at?: string | null;
  /** The maker's reason: `reason` (holiday events) or `note` (season ranges). */
  reason?: string | null;
  note?: string | null;
  end_reason?: string | null;
};

/** What the viewer may do on a season range or holiday event, as the pure `changeActions` of ui/booking/priceVersions.ts
 *  returns it (approve / reject / withdraw on a pending row, end_approve / end_reject on an ending one). */
type ChangeActionsOf<T> = (row: T) => string[];

/** The rows of a season range or holiday event table waiting for a second person, as PendingBand items: a pending row
 *  (its proposal) and an ending row (a request to end an approved one, titled with `ending`). The flags come from the
 *  page's `changeActions`, so the band offers exactly the buttons the table offered before (AA-1158: the business owner
 *  approves her own row, flagged; never rejects it). */
export function changeItems<T extends ChangeLike>(
  rows: T[],
  what: (row: T) => string,
  actionsOf: ChangeActionsOf<T>,
  ending: (title: string) => string,
  me: string | undefined,
): PendingRow[] {
  return rows
    .filter((r) => r.state === "pending" || r.state === "ending")
    .map((r) => (r.state === "ending" ? endingItem(r, actionsOf(r), ending(what(r)), me) : proposalItem(r, actionsOf(r), what(r), me)));
}

/** A pending range or event: its maker's proposal. */
function proposalItem(r: ChangeLike, actions: string[], title: string, me: string | undefined): PendingRow {
  const mine = !!me && r.created_by.id === me;
  const canApprove = actions.includes("approve");
  return {
    id: r.id, title, by: nameOf(r.created_by), at: r.created_at ?? null, mine, canApprove,
    canReject: actions.includes("reject"), selfApprove: mine && canApprove, reason: r.reason ?? r.note ?? null,
  };
}

/** An ending range or event: a request to remove an approved one, asked by `end_requested_by`. */
function endingItem(r: ChangeLike, actions: string[], title: string, me: string | undefined): PendingRow {
  const mine = !!me && r.end_requested_by?.id === me;
  const canApprove = actions.includes("end_approve");
  return {
    id: r.id, title, by: nameOf(r.end_requested_by), at: r.end_requested_at ?? null, mine, canApprove,
    canReject: actions.includes("end_reject"), selfApprove: mine && canApprove, reason: r.end_reason ?? null,
  };
}

/** The undoable agency tier move (S300 J-01): one live change per agency. `begin` starts a move and returns its ticket;
 *  a later `begin` or a `cancel` for the same agency supersedes it, so its commit does nothing (`live` is false) and
 *  only the agency's latest choice is written. Pure (no React), so it is unit tested. */
export function moveTickets() {
  const latest = new Map<string, number>();
  let next = 0;
  return {
    begin(key: string): number {
      next += 1;
      latest.set(key, next);
      return next;
    },
    cancel(key: string): void {
      latest.delete(key);
    },
    live(key: string, ticket: number): boolean {
      return latest.get(key) === ticket;
    },
    /** The ticket's change is settled (written or undone): forget it unless a newer one replaced it. */
    settle(key: string, ticket: number): boolean {
      if (latest.get(key) !== ticket) return false;
      latest.delete(key);
      return true;
    },
  };
}
