// ui/booking/priceVersions.ts
// AA-1091 (bk-054 / bk-055) — pure helpers of the price versions drawer, Pricing → Seasons and Pricing → Holiday
// events: which buttons a person sees on a version, a season range or a holiday event (the API decides; this only
// hides what it would refuse: the maker never approves their own change), which of them needs a reason, the tone of
// each state, the short text of a diff row, and who made or decided a change (a person, never a raw id).
//
// Import-free on purpose: priceVersions.test.mjs loads this file with Node's type stripping (`npm run test:unit`).

export type ChangeState = "pending" | "approved" | "rejected" | "withdrawn" | "ending" | "ended";
export type ChangeAction = "approve" | "reject" | "withdraw" | "end" | "end_approve" | "end_reject";
export type VersionAction = "edit" | "submit" | "withdraw" | "approve" | "reject";
export type Tone = "neutral" | "warning" | "success" | "info" | "danger";

/** A maker or checker as the API returns it: a staff member's id and directory name, or a system marker
 *  (`migration:bk-054`, `system:bk_trip_plan_sync`, `seed:…`) with no name. */
export interface Person {
  id: string;
  name: string | null;
}

/** What to show for a person: the name; a label for a system marker; the id only as a last resort. */
export function personText(
  p: Person | null | undefined,
  labels: { migration: string; system: string; seed: string; nobody: string },
): string {
  if (!p) return labels.nobody;
  if (p.name) return p.name;
  if (p.id.startsWith("migration:")) return labels.migration;
  if (p.id.startsWith("system:")) return labels.system;
  if (p.id.startsWith("seed:")) return labels.seed;
  return p.id;
}

/** Actions that carry a reason (ADR 0005b d1): every one but the two approvals. */
export function needsReason(action: ChangeAction | "approve_plan_calendar"): boolean {
  return action !== "approve" && action !== "end_approve" && action !== "approve_plan_calendar";
}

/** The actions on a season range or a holiday event in its state. */
export function changeActions(
  item: { state: ChangeState; created_by: Person; end_requested_by: Person | null },
  me: string | undefined,
  canWrite: boolean,
  canApprove: boolean,
  /** AA-1158: the caller is the business owner and may approve her own proposal (flagged; never a rejection, a
   * stop-sale or a removal: the caller passes false for those). */
  selfApprove = false,
): ChangeAction[] {
  const out: ChangeAction[] = [];
  const mine = item.created_by.id === me;
  if (item.state === "pending") {
    out.push(...pendingActions(mine, canWrite, canApprove, selfApprove));
  } else if (item.state === "approved") {
    if (canWrite) out.push("end");
  } else if (item.state === "ending") {
    if (canApprove && item.end_requested_by?.id !== me) out.push("end_approve", "end_reject");
  }
  return out;
}

/** A pending row: a second person approves or rejects it; its maker withdraws it; AA-1158: the business owner may
 *  also approve her own (flagged), never reject it. */
function pendingActions(mine: boolean, canWrite: boolean, canApprove: boolean, selfApprove: boolean): ("approve" | "reject" | "withdraw")[] {
  const out: ("approve" | "reject" | "withdraw")[] = [];
  if (canApprove && (!mine || selfApprove)) out.push("approve");
  if (canApprove && !mine) out.push("reject");
  if (canWrite && mine) out.push("withdraw");
  return out;
}

/** The actions on a price list version: the maker edits, submits and withdraws a draft (and withdraws a pending one);
 *  a second person approves or rejects a pending one and withdraws a published one. */
export function versionActions(
  v: { status: string; created_by: Person },
  me: string | undefined,
  canWrite: boolean,
  canApprove: boolean,
  /** AA-1158: the caller is the business owner and may approve her own version (flagged; reject / withdraw stay
   * two-person). */
  selfApprove = false,
): VersionAction[] {
  const mine = v.created_by.id === me;
  if (v.status === "draft") return canWrite && mine ? ["edit", "submit", "withdraw"] : [];
  if (v.status === "pending") return pendingActions(mine, canWrite, canApprove, selfApprove);
  if (v.status === "published") return canApprove && !mine ? ["withdraw"] : [];
  return [];
}

/** How a pending version's row in the PendingBand behaves (AA-1241): who may approve, reject or withdraw it. A
 *  version whose last travel date is before `today` prices no date any more, so the band offers Reject only (the
 *  approval would publish nothing quotable; the row's title says why). `today` and the window are ISO dates. */
export interface VersionBandFlags {
  mine: boolean;
  canApprove: boolean;
  canReject: boolean;
  selfApprove: boolean;
  canWithdraw: boolean;
  passed: boolean;
}

export function versionBandFlags(
  v: { status: string; created_by: Person; travel_to: string },
  actions: VersionAction[],
  me: string | undefined,
  today: string,
): VersionBandFlags {
  const mine = !!me && v.created_by.id === me;
  const passed = v.travel_to < today;
  const canApprove = v.status === "pending" && actions.includes("approve") && !passed;
  return {
    mine,
    canApprove,
    canReject: v.status === "pending" && actions.includes("reject"),
    selfApprove: mine && canApprove,
    canWithdraw: actions.includes("withdraw"),
    passed,
  };
}

export const VERSION_TONE: Record<string, Tone> = {
  draft: "neutral",
  pending: "warning",
  published: "success",
  superseded: "info",
  rejected: "danger",
  withdrawn: "neutral",
};

export const CHANGE_TONE: Record<ChangeState, Tone> = {
  pending: "warning",
  approved: "success",
  rejected: "danger",
  withdrawn: "neutral",
  ending: "warning",
  ended: "neutral",
};

export const SEASON_TONE: Record<string, Tone> = { low: "neutral", high: "info", peak: "warning", festive: "danger" };

/** "+12.0 %", "-3.5 %", "new" or "same" for one diff row. */
export function changeText(row: { kind: string; change_pct: string | null }): string {
  if (row.kind === "added" || row.change_pct === null) return "new";
  const pct = Number(row.change_pct);
  if (pct === 0) return "same";
  return `${pct > 0 ? "+" : ""}${row.change_pct} %`;
}

/** A holiday event code from its name ("Lunar New Year" -> "lunar_new_year"), the same every year. */
export function eventCode(name: string): string {
  const code = name
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 40);
  return /^[a-z]/.test(code) ? code : `e_${code}`.slice(0, 40);
}

// ── AA-1400: the review sheet ────────────────────────────────────────────────

/** Why the server keeps a pending version off a batch (app/catalog/price_version_batch.py REASONS, same order). */
export const SHEET_REASONS = [
  "not_pending",
  "own_version",
  "provisional",
  "no_diff",
  "first_price",
  "rows_removed",
  "highlighted",
  "below_floor",
  "floor_unknown",
  "window_passed",
] as const;
export type SheetReason = (typeof SHEET_REASONS)[number];

/** The message key of a reason (reviewSheet.messages.ts); an unknown reason from a newer API reads as "other". */
export function sheetReasonKey(reason: string): `reason_${SheetReason}` | "reason_other" {
  return (SHEET_REASONS as readonly string[]).includes(reason) ? (`reason_${reason}` as `reason_${SheetReason}`) : "reason_other";
}

/** The items a batch sends: the ticked ones the server marked eligible, each with the SHA-256 of the frozen diff the
 *  sheet loaded (never one the client computes). The client never makes an item eligible. */
export function batchSelection(
  items: readonly { id: string; eligible: boolean; diff_sha256: string | null }[],
  ticked: ReadonlySet<string>,
): { id: string; diff_sha256: string }[] {
  return items
    .filter((i) => i.eligible && ticked.has(i.id) && !!i.diff_sha256)
    .map((i) => ({ id: i.id, diff_sha256: i.diff_sha256 as string }));
}

/** Pre-ticked when the sheet opens: every eligible item. */
export function eligibleIds(items: readonly { id: string; eligible: boolean }[]): Set<string> {
  return new Set(items.filter((i) => i.eligible).map((i) => i.id));
}

/** How many versions one approve-batch request carries. A transport size, not a business cap: each version is an
 *  approval, a re-check and a matrix rebuild on the server, so a request of this size stays far inside the API Gateway
 *  timeout. Must stay at or under the API's input bound (backend app/catalog/price_version_batch.py BATCH_MAX). */
export const BATCH_CHUNK = 10;

/** The selection cut into requests of at most `size`, in order (sent one after another, never in parallel). */
export function batchChunks<T>(selection: readonly T[], size: number = BATCH_CHUNK): T[][] {
  const step = Math.max(1, Math.floor(size));
  const out: T[][] = [];
  for (let i = 0; i < selection.length; i += step) out.push(selection.slice(i, i + step));
  return out;
}

/** The sheet rows of a selection, in sheet order (the confirm names each version the one action approves). */
export function selectedRows<T extends { id: string }>(items: readonly T[], selection: readonly { id: string }[]): T[] {
  const ids = new Set(selection.map((s) => s.id));
  return items.filter((i) => ids.has(i.id));
}

/** "Submit all drafts of this import file" shows only on the caller's own open workbook-import draft, for someone who
 *  may write versions (ImportFileSubmit.tsx). Pure. */
export function canSubmitFile(
  detail: { source: string; status: string; created_by: { id: string } },
  me: string,
  canWrite: boolean,
): boolean {
  return canWrite && detail.source === "import" && detail.status === "draft" && detail.created_by.id === me;
}
