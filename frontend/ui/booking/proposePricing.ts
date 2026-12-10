// ui/booking/proposePricing.ts
// AA-1241 (S300 UI audit P2-08, decision D4) — the pure rules behind the one maker-checker style of Pricing: the
// preview of a proposed rule against the rule in force, and the pending rows of a rules / FX / cancellation-fee table
// as kit PendingBand items. The pages (rules/_parts/PolicyDrawers.tsx, _shared/CloseRow.tsx) render them.
//
// Import-free on purpose: proposePricing.test.mjs loads this file with Node's type stripping (`npm run test:unit`).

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
export type PendingRow = { id: string; title: string; by: string | null; at: string; mine: boolean; canApprove: boolean };

/** The pending rows of one kind as PendingBand items; `what` names a row ("EUR rate from 2026-11-20"). A row past its
 *  day can no longer be approved (409 effective_date_passed), so its title says so (`dayPassed`); the second person may
 *  still reject it (can_reject), the maker withdraw it (can_withdraw). */
export function pendingItems<T extends ClosableLike>(rows: T[], what: (row: T) => string, dayPassed: string): PendingRow[] {
  return rows
    .filter((r) => r.status === "pending")
    .map((r) => ({
      id: r.id,
      title: r.day_passed ? `${what(r)} (${dayPassed})` : what(r),
      by: r.created_by ? (r.created_by.name ?? r.created_by.id) : null,
      at: r.created_at,
      mine: r.can_withdraw,
      canApprove: r.can_approve || r.can_reject,
    }));
}
