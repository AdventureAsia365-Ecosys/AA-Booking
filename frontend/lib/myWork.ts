// lib/myWork.ts
// AA-1159 — the My work band of the staff dashboard: one tile per work queue, shown by capability (never by person).
// GET /booking/my-work/summary (backend app/my_work.py) answers the caller's tiles with the count, the oldest item or
// the earliest due date, and the target list's filter; this table keeps the page path, label and icon name of each key.
// The keys and capabilities must stay those of backend app/my_work.py TILES (tests/unit/test_aa1159_my_work.py reads
// this file). A tile opens `path` + the API's `filter` as the query string, the exact view its count was taken from.
// AA-1318: the Today page (app/(staff)/today) draws these queues with the kit NeedsYouNow (lib/todayRows.ts): bands by
// urgency instead of the old tile groups; the queues with nothing waiting fold into one line there.

export type MyWorkGroup = "work" | "approve";

export interface MyWorkTileSpec {
  key: string;
  capability: string;
  group: MyWorkGroup;
  /** The list page the tile opens (its query string comes from the API's `filter`). */
  path: string;
  label: string;
  /** Accessible name of the tile link. */
  aria: string;
  /** The hint when nothing waits. */
  empty: string;
  /** AA-1318: what one named item of the queue is, shown before its title on Today ("On-request line"). S309 UAT: one
   *  record can wait in two queues (an approved bill past its due date is overdue AND to pay), so queues whose items
   *  can overlap name their own step ("Overdue supplier bill", "Supplier bill to pay"): the two rows say why each is
   *  there (lib/todayRows.test.mjs). */
  itemType?: string;
  /** AA-1405: what fills `{0}` in the label: the tile's window start (`filter.from`, an ISO day) or its `days`. */
  labelArg?: "from" | "days";
  /** AA-1405: a watch row with nothing in it is left out of Today (it never folds into "nothing waiting"). */
  hideWhenEmpty?: boolean;
}

export const MY_WORK_TILES: readonly MyWorkTileSpec[] = [
  {
    // AA-1318: case writers only (a reader of cases has no case of its own to work).
    key: "my_open_cases",
    capability: "trip_case.write",
    group: "work",
    path: "/cases",
    label: "My open cases",
    aria: "My open cases: open my open cases",
    empty: "Nothing assigned to you",
    itemType: "Trip case",
  },
  {
    // AA-1190: the overdue checks you own (owner=me); the unowned ones are the next tile.
    key: "trip_checks_overdue",
    capability: "ops.read",
    group: "work",
    path: "/trip-checks",
    label: "Trip checks overdue: yours",
    aria: "Trip checks overdue: yours: open your overdue checks",
    empty: "Nothing overdue",
    itemType: "Trip check",
  },
  {
    key: "trip_checks_unassigned",
    capability: "ops.write",
    group: "work",
    path: "/trip-checks",
    label: "Trip checks overdue: no owner",
    aria: "Trip checks overdue: no owner: open the overdue checks nobody owns",
    empty: "Nothing overdue",
    itemType: "Trip check",
  },
  {
    key: "b2b_on_request",
    capability: "b2b_desk.read",
    group: "work",
    path: "/b2b-desk",
    label: "On-request lines",
    aria: "On-request lines: open the lines waiting for an answer",
    empty: "Nothing waits for an answer",
    itemType: "On-request line",
  },
  {
    key: "supplier_bills_overdue",
    capability: "bill.read",
    group: "work",
    path: "/billing",
    label: "Supplier bills overdue",
    aria: "Supplier bills overdue: open the overdue bills",
    empty: "Nothing overdue",
    itemType: "Overdue supplier bill",
  },
  {
    key: "supplier_bills_due_soon",
    capability: "bill.read",
    group: "work",
    path: "/billing",
    label: "Supplier bills due soon",
    aria: "Supplier bills due soon: open the bills falling due",
    empty: "Nothing due soon",
    itemType: "Supplier bill due soon",
  },
  {
    key: "agency_invoices_overdue",
    capability: "agency_billing.read",
    group: "work",
    path: "/agency-billing",
    label: "Agency invoices overdue",
    aria: "Agency invoices overdue: open the overdue invoices",
    empty: "Nothing overdue",
    itemType: "Agency invoice",
  },
  {
    // AA-1177: published supplier contracts of every kind ending within Pricing > Policy contract_expiry_alert_days.
    key: "contracts_ending_soon",
    capability: "supply.write",
    group: "work",
    path: "/suppliers",
    label: "Contracts ending soon",
    aria: "Contracts ending soon: open the supplier contracts that end within the warning window",
    empty: "No contract ends soon",
  },
  {
    // AA-1446: published price versions ending within the earliest step of Pricing > Policy price_version_reminder_days
    // that no later version of the tour follows (Price setup ?ending_versions=all).
    key: "price_versions_ending",
    capability: "price_version.write",
    group: "work",
    path: "/pricing/workbench",
    label: "Price versions ending",
    aria: "Price versions ending: open the price versions that end soon with no version after them",
    empty: "No price version ends soon",
    itemType: "Price version ending",
  },
  {
    key: "supplier_bills_to_approve",
    capability: "bill.approve",
    group: "approve",
    path: "/billing",
    label: "Supplier bills to approve",
    aria: "Supplier bills to approve: open the bills waiting for approval",
    empty: "Nothing to approve",
    itemType: "Supplier bill to approve",
  },
  {
    key: "supplier_bills_to_pay",
    capability: "payout.write",
    group: "approve",
    path: "/billing",
    label: "Supplier bills to pay",
    aria: "Supplier bills to pay: open the approved bills",
    empty: "Nothing to pay",
    itemType: "Supplier bill to pay",
  },
  {
    key: "agency_payments_to_approve",
    capability: "agency_payment.approve",
    group: "approve",
    path: "/agency-billing",
    label: "Agency payments to approve",
    aria: "Agency payments to approve: open the recorded payments",
    empty: "Nothing to approve",
  },
  {
    key: "stop_sales_to_review",
    capability: "stop_sale.approve",
    group: "approve",
    path: "/stop-sales",
    label: "Stop-sales to review",
    aria: "Stop-sales to review: open the stop-sales waiting for a second person",
    empty: "Nothing to review",
  },
  {
    key: "suppliers_to_activate",
    capability: "supplier.activate",
    group: "approve",
    path: "/suppliers",
    label: "Suppliers to activate",
    aria: "Suppliers to activate: open the pending suppliers",
    empty: "Nothing to activate",
  },
  {
    key: "billing_changes_to_approve",
    capability: "billing_config.approve",
    group: "approve",
    path: "/agency-billing",
    label: "Billing changes to approve",
    aria: "Billing changes to approve: open the billing settings with a pending change",
    empty: "Nothing to approve",
  },
  {
    key: "supplier_bank_to_approve",
    capability: "supplier_bank.approve",
    group: "approve",
    path: "/suppliers",
    label: "Bank account changes to approve",
    aria: "Bank account changes to approve: open the suppliers with a pending bank account",
    empty: "Nothing to approve",
  },
  {
    // AA-1190: the pending price versions the viewer may approve (never their own, unless the business owner may).
    key: "price_versions_to_approve",
    capability: "price_version.approve",
    group: "approve",
    path: "/pricing/workbench",
    label: "Price versions to approve",
    aria: "Price versions to approve: open the versions waiting for approval",
    empty: "Nothing to approve",
  },
  {
    key: "addons_to_publish",
    capability: "addon.approve",
    group: "approve",
    path: "/add-ons",
    label: "Add-ons to publish",
    aria: "Add-ons to publish: open the drafts you may publish",
    empty: "Nothing to publish",
  },
  {
    key: "season_changes_to_approve",
    capability: "season.approve",
    group: "approve",
    path: "/pricing/seasons",
    label: "Season changes to approve",
    aria: "Season changes to approve: open the season changes you may approve",
    empty: "Nothing to approve",
  },
  {
    key: "holiday_events_to_approve",
    capability: "season.approve",
    group: "approve",
    path: "/pricing/holiday-events",
    label: "Holiday events to approve",
    aria: "Holiday events to approve: open the holiday event changes you may approve",
    empty: "Nothing to approve",
  },
  {
    key: "owner_self_approvals",
    capability: "audit.read",
    group: "work",
    path: "/audit-log",
    label: "Business-owner self-approvals",
    aria: "Business-owner self-approvals this month: open them in the audit log",
    empty: "None this month",
  },
  {
    // AA-1405: the decisions the rules made on their own since the window start (Pricing > Policy
    // rule_decisions_window_days, ICT days; a Monday reaches back to Saturday). A watch row, hidden when 0.
    key: "rule_decisions",
    capability: "audit.read",
    group: "work",
    path: "/audit-log",
    label: "Decided by rules since {0}",
    labelArg: "from",
    aria: "Decided by rules: open the system's own decisions in the audit log",
    empty: "None in this window",
    hideWhenEmpty: true,
  },
  {
    // AA-1416 (replaces the AA-1412 AA-loss row): agency cancellations with a contract mismatch (a supplier fee that
    // could not be passed on to the agency, or a supplier confirming a fee above its contract), over Pricing > Policy
    // cancellation_aa_loss_window_days (ICT days, today included). A watch row: no due date, no reminder; each named
    // item is a case with the gap and the suppliers, opening the case.
    key: "cancellations_contract_mismatch",
    capability: "audit.read",
    group: "work",
    path: "/audit-log",
    label: "Cancellations with a contract mismatch (last {0} days)",
    labelArg: "days",
    aria: "Cancellations with a contract mismatch: open them in the audit log",
    empty: "No contract mismatch",
    itemType: "Cancelled booking",
  },
];

export const MY_WORK_CAPABILITIES: readonly string[] = [...new Set(MY_WORK_TILES.map((t) => t.capability))];

/** Does a holder of `permissions` get a My work band at all (at least one tile capability)? */
export function hasMyWork(permissions: readonly string[]): boolean {
  return MY_WORK_CAPABILITIES.some((c) => permissions.includes(c));
}

/** The English label of a tile with its `{0}` filled from the tile (AA-1405); a label without `{0}` as it is. */
export function tileLabel(
  spec: Pick<MyWorkTileSpec, "label" | "labelArg">,
  tile: { filter?: Record<string, string>; days?: number | null },
): string {
  if (!spec.labelArg || !spec.label.includes("{0}")) return spec.label;
  const arg = spec.labelArg === "from" ? tile.filter?.from : tile.days != null ? String(tile.days) : undefined;
  return arg ? spec.label.replace("{0}", arg) : spec.label.replace(/\s*\S*\s*\{0\}.*$/, "");
}

export function tileSpec(key: string): MyWorkTileSpec | undefined {
  return MY_WORK_TILES.find((t) => t.key === key);
}

/** The tile's target: its page path and the API's filter as the query string (keys in the API's order). */
export function tileHref(path: string, filter: Record<string, string>): string {
  const qs = new URLSearchParams(Object.entries(filter).filter(([, v]) => v !== "")).toString();
  return qs ? `${path}?${qs}` : path;
}

// ── Price setup progress (AA-1190) ───────────────────────────────────────────

/** The steps the card shows, in the workbench's order, each opening /pricing/workbench?next_step=<step>. */
export const PRICE_SETUP_STEPS: readonly { step: string; label: string }[] = [
  { step: "add_components", label: "Need hotels and services" },
  { step: "fix_inactive", label: "Inactive hotel or service" },
  { step: "load_rates", label: "Need supplier rates" },
  { step: "approve_fx", label: "Need an FX rate" },
  { step: "approve_rule", label: "Need a pricing rule" },
  { step: "recompute", label: "Ready to recompute" },
  // AA-1318: one vocabulary with the price setup page: "Sellable" = done, this step = the switch is the last thing left.
  { step: "make_sellable", label: "Ready to make sellable" },
];

/** Who gets the card: the price setup makers who may read the workbench (backend app/my_work.py). */
export function hasPriceSetup(permissions: readonly string[]): boolean {
  return permissions.includes("price_version.write") && permissions.includes("pricing.read");
}

export function workbenchStepHref(step: string): string {
  return tileHref("/pricing/workbench", { next_step: step });
}
