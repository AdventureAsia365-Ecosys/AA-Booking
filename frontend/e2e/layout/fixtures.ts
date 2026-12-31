// e2e/layout/fixtures.ts
// AA-910 — fixture answers for the layout check (`npm run test:layout`, Playwright project "layout-mock").
//
// The staff pages read the Booking API through the BFF (`/api/booking/<path>`); the spec intercepts those requests in
// the browser and answers them from `answer()` below. The data is deliberately the WORST realistic case for width:
// full pages (25 rows), long company / hotel / service / tour names, long e-mails, long contract titles, every
// optional column filled, FX rates with six decimals and a long source. Shapes are typed against lib/api, so a
// change in an API type that a fixture no longer satisfies fails `npm run typecheck`.
// S250 (after Nghiệp's live check on Dev): the rows also mix in the shapes Dev really has — staff without a CIS role or
// a name, cases without a date ("16 days" / "no date yet"), single- and multi-leg cases, two-digit pax, a customer row
// with three badges (status + Blocked + Merge review), customers without a phone, hotels without stars or a place.
//
// Nothing here is real: names, codes and e-mails are invented (example.test domains).

import type {
  AuditLogItem,
  CaseVersion,
  CursorPage,
  NotificationFeed,
  OffsetPage,
  StaffDetail,
  StaffMe,
  StaffProfile,
  TripCaseDetail,
  TripCaseListItem,
  TripCaseStatus,
  TripCaseSummary,
  VersionListItem,
} from "../../lib/api/types";
import type {
  ContractWithoutTiers,
  SupplierActivity,
  SupplierContract,
  SupplierDetail,
  SupplierList,
  SupplierSummary,
} from "../../lib/api/suppliers";
import type {
  Hotel,
  HotelDetail,
  MediaList,
  Page,
  RoomType,
  Service,
  ServiceDetail,
  SupplierRate,
  SupplyContent,
  SupplyMedia,
  SupplyOption,
} from "../../lib/api/supply";
import type { CancellationPolicyRow, FxRateRow, PolicyList, PricingRuleRow } from "../../lib/api/pricingPolicy";
import type { RoleTabs } from "../../lib/api/roleTabs";
import { TAB_IDS } from "../../lib/rbac";
import type { AssortmentPreview, AssortmentRule, Listed, PartnerTariff, PartnerTerms, RateCardRow, TierDiscountRow, TierList } from "../../lib/api/agencyPricing";
import type { PriceReadiness, ReadinessItem, ReadinessStatus } from "../../lib/api/priceReadiness";
import type { ParamVersion, PolicyListing, PolicyParam } from "../../lib/api/policyParams";
import type { ComponentSuggestions, NextStep, PlanComponents, SuggestionCandidate, Workbench, WorkbenchItem } from "../../lib/api/priceWorkbench";
import type { DmcSuggestions, TourDmcs, TourHotels } from "../../lib/api/tourChoices";
import type { HolidayEvent, Person, PlanCalendar, PriceVersion, SeasonCalendar, SeasonCode, SeasonTimelineItem, VersionDetail, VersionList } from "../../lib/api/priceVersions";
import type { OrphanedPlanItem, PriceMatrix, TripPlanDetail, TripPlanFacets, TripPlanListItem } from "../../lib/api/tripPlans";
import type {
  DeskDepartures, DeskInbox, DeskSummary, FunnelHold, FunnelPage, FunnelQuote, InboxItem, OnRequestLine, OnRequestPage,
} from "../../lib/api/b2bDesk";
import type { Allotment, AllotmentList, Departure, DepartureList } from "../../lib/api/departures";
import type { BoardDeparture, BoardDetail, BoardPage } from "../../lib/api/departureBoard";
import type { CountryDetail, CountryItem, CountryList, DestinationDetail, DestinationItem, DestinationPage } from "../../lib/api/geo";
import type { Page as BillingPage } from "../../lib/api/billing";
import type { Operability } from "../../lib/api/operability";
import type { LifecycleRun, TripCheck, TripCheckPage, TripReadiness, TripReadinessPage } from "../../lib/api/tripChecks";
import type { CloseQueuePage, CloseQueueRow } from "../../lib/api/caseClose";
import type { SupplierBooking, SupplierBookingPage, SupplierBookingSummary } from "../../lib/api/supplierBookings";
import type { MyWorkSummary, PriceSetupProgress } from "../../lib/api/myWork";
import type { Decision, OwnerToday } from "../../lib/api/ownerToday";
import type { StopSale, StopSalePage } from "../../lib/api/stopSales";
import type { AddonOffer, AddonPage, ExpiringContract } from "../../lib/api/addons";
import type { SupplierBill, SupplierBillsSummary } from "../../lib/api/supplierBills";
import type { StaffRoles } from "../../lib/api/staffRoles";
import type { AgencyProfitMonth, CaseProfit, DepartureCosts, DepartureProfit, FinanceDeparture, OrderLine, SupplierOrder } from "../../lib/api/finance";
import type {
  AgencyInvoice,
  AgencyInvoiceDetail,
  AgencyInvoiceLine,
  AgencyInvoiceStatus,
  AgencyPayment,
  AgencyPaymentStatus,
  BillingEntity,
  BillingHealth,
  BillingStatusRow,
  BillingTerms,
  DraftRun,
  InvoiceKind,
  Page as AgencyBillingPage,
  InvoiceCounts,
  InvoicePage,
  Summary as AgencyBillingSummary,
  TaxRule,
  TermsBasis,
  TermsClause,
} from "../../lib/api/agencyBilling";
import staffMeJson from "./staff-me.json";

/** The browser clock during the check (layout.spec.ts freezes it with page.clock.setFixedTime): the run gives the same
 *  pixels on any day. It matches the `today` the pricing fixtures report. */
export const CLOCK = "2026-10-23T02:00:00+00:00";
// Every fixture timestamp is more than 7 days before CLOCK, so each relative "Updated" / "Last seen" / "Last activity"
// renders the absolute date (DateText relativeTime) — the widest form, and the one Dev shows for most rows. September
// is the widest en-GB short month in Poppins ("28 Sept 2026" = 78 px at 12 px; "1 Jul 2026" = 58 px), and the day has
// two digits.
const NOW = "2026-09-28T08:15:00+00:00";
const EARLIER = "2026-09-20T03:40:00+00:00";
const ROWS = 25; // the default page size of every list page
const pad = (n: number, w = 6) => String(n).padStart(w, "0");
const uuid = (prefix: string, i: number) => `${prefix}${prefix}${prefix}${prefix}-0000-4000-8000-${pad(i, 12)}`;
const range = (n: number) => Array.from({ length: n }, (_, i) => i);

const PERSON_NAMES = [
  "Nguyen Thi Thanh Huong-Phuong",
  "Tran Van Contracting-Officer",
  "Le Thi Second-Approver Manager",
  "Pham Quoc Bao-Long Sales Lead",
];
const PLACE = { id: "dest-hoi-an", name: "Hoi An Ancient Town and Riverside Quarter", country: "Vietnam" };

// ── Staff ────────────────────────────────────────────────────────────────────
/** The signed-in staff member (same file the SSR stub serves): an admin, so every page and action is shown. */
export const STAFF_ME: StaffMe = { ...staffMeJson, role: "admin" };

const ROLES = ["admin", "sales", "contracting", "content_creator"] as const;
function staffProfile(i: number): StaffProfile {
  return {
    cis_user_id: `u-${pad(i, 3)}`,
    email: `${PERSON_NAMES[i % 4].toLowerCase().replace(/[^a-z]+/g, ".")}${i}@long-company-mail-domain.example.test`,
    // A profile whose CIS account has no display name shows the e-mail as the name (Dev has such rows).
    name: i % 7 === 6 ? null : `${PERSON_NAMES[i % 4]} ${i}`,
    role: ROLES[i % 4],
    active: i % 5 !== 0,
    // Dev: seeded profiles have no CIS role ("—"); the others are admin / reviewer.
    cis_role: i % 6 === 5 ? null : i % 4 === 0 ? "admin" : "reviewer",
    created_at: EARLIER,
    last_seen_at: i % 3 ? NOW : null,
    managed_in_directory: i % 2 === 0,
  };
}

function staffDetail(id: string): StaffDetail {
  return {
    ...staffProfile(1),
    cis_user_id: id,
    updated_at: NOW,
    open_assignments: range(12).map((i) => ({
      role: i % 2 ? "sales" : "operations",
      assigned_at: EARLIER,
      trip_case_id: uuid("c", i),
      code: `TC-${pad(i + 1)}`,
      status: OPEN_STATUSES[i % OPEN_STATUSES.length],
      start_date: "2027-01-14",
      channel: i % 7 === 3 ? ("b2b" as const) : ("b2c" as const),
    })),
    counts: { open_assignments: 12, assignments: 57 },
  };
}

// ── Trip cases ───────────────────────────────────────────────────────────────
const OPEN_STATUSES: TripCaseStatus[] = [
  "new_inquiry",
  "discovery",
  "building",
  "proposal_sent",
  "confirmed",
  "supplier_confirming",
  "invoice_sent",
  "payment_pending",
  "paid",
  "pre_departure",
  "on_trip",
];

function tripCase(i: number): TripCaseListItem {
  // Dev has cases without a date (a TripPlanner inquiry gives a length, not a day) and single-leg cases next to
  // multi-leg ones. Dated rows use September dates, the widest en-GB month.
  const dated = i % 6 !== 5;
  const legs = i % 4 === 1 ? 1 : 3;
  return {
    id: uuid("c", i),
    code: `TC-${pad(i + 1)}`,
    status: OPEN_STATUSES[i % OPEN_STATUSES.length],
    channel: i % 7 === 3 ? "b2b" : "b2c",
    party_tenant_id: i % 7 === 3 ? "agency-tenant-with-a-long-identifier-0001" : null,
    trip_style: "Private family adventure with soft trekking",
    start_date: dated ? "2027-09-28" : null,
    end_date: dated ? "2027-10-17" : null,
    pax: 12,
    pax_adults: 10,
    pax_children: 2,
    currency: "USD",
    notes: "Two children under 10; one guest needs step-free access at every hotel.",
    source_system: i % 3 === 0 ? "tripplanner" : "manual",
    source_id: i % 3 === 0 ? `inq-${pad(i, 10)}` : null,
    created_at: EARLIER,
    updated_at: NOW,
    assignees: [
      { cis_user_id: "u-001", role: "sales", name: `${PERSON_NAMES[3]}`, assigned_at: EARLIER },
      { cis_user_id: "u-002", role: "operations", name: `${PERSON_NAMES[1]}`, assigned_at: EARLIER },
    ],
    countries: ["Vietnam", "Cambodia", "Laos", "Thailand"],
    latest_version: (i % 4) + 1,
    trip_title: i % 5 === 4 ? null : "Grand Indochina Discovery: Hanoi, Ha Long Bay, Hoi An, Angkor and the Mekong Delta",
    leg_titles: [
      "Hanoi Old Quarter and Ha Long Bay overnight cruise",
      "Hoi An Ancient Town, lantern workshop and My Son sanctuary",
      "Siem Reap temples of Angkor with a private archaeologist",
    ].slice(0, legs),
    leg_count: legs,
    duration_days: dated ? 20 : 16,
    trip_end_date: dated ? "2027-10-17" : null,
  };
}

const BY_STATUS = Object.fromEntries(
  [...OPEN_STATUSES, "completed", "cancelled"].map((s, i) => [s, 3 + ((i * 7) % 23)]),
) as Record<TripCaseStatus, number>;

const TRIP_CASE_SUMMARY: TripCaseSummary = {
  open: 214,
  new_inquiry: BY_STATUS.new_inquiry,
  mine: 37,
  proposals_awaiting: 18,
  by_status: BY_STATUS,
  mom_delta: { created_this_month: 61, created_last_month: 48, delta: 13 },
};

function caseVersion(n: number): CaseVersion {
  const badge = n === 1 ? "superseded" : n === 2 ? "sent" : n === 3 ? "approved" : "draft";
  return {
    id: uuid("e", n),
    version_number: n,
    title: "Grand Indochina Discovery with private guides, boutique hotels and a two-night Mekong river cruise",
    notes: "Customer asked for a slower pace in Hoi An and one free day in Siem Reap.",
    total_price: "48250.75",
    currency: "USD",
    channel: "b2c",
    valid_until: "2026-11-30",
    fx_locked: { rate: "25432.500000", as_of: NOW },
    is_sent_to_customer: badge !== "draft",
    sent_at: badge !== "draft" ? NOW : null,
    sent_by: badge !== "draft" ? "u-001" : null,
    is_approved: badge === "approved",
    approved_at: badge === "approved" ? NOW : null,
    approved_by: badge === "approved" ? "u-003" : null,
    approval_note: null,
    created_by: "u-001",
    created_at: EARLIER,
    updated_by: "u-001",
    updated_at: NOW,
    badge,
    item_count: 18 + n,
  };
}

function tripCaseDetail(ref: string): TripCaseDetail {
  const { latest_version: _latest, ...base } = tripCase(0);
  void _latest;
  return {
    ...base,
    code: ref,
    inquiry_snapshot: null,
    inbox_event_id: null,
    legs: [
      { position: 1, source_tour_id: "tour-1", day_from: 1, day_to: 6 },
      { position: 2, source_tour_id: "tour-2", day_from: 7, day_to: 13 },
      { position: 3, source_tour_id: "tour-3", day_from: 14, day_to: 20 },
    ],
    versions: [1, 2, 3, 4, 5, 6].map(caseVersion),
    status_history: [
      { from_status: null, to_status: "new_inquiry", changed_by: "u-001", note: null, changed_at: EARLIER },
      { from_status: "new_inquiry", to_status: "discovery", changed_by: "u-001", note: "Called the customer", changed_at: NOW },
    ],
    assignments: [],
    allowed_transitions: ["building", "cancelled"],
    tour_alerts: [],
  };
}

function versionListItem(i: number): VersionListItem {
  const { updated_by: _u, ...v } = caseVersion((i % 4) + 1);
  void _u;
  return {
    ...v,
    id: uuid("f", i),
    trip_case_id: uuid("c", i),
    trip_case_code: `TC-${pad(i + 1)}`,
    trip_case_status: OPEN_STATUSES[i % OPEN_STATUSES.length],
    trip_case_channel: i % 7 === 3 ? "b2b" : "b2c",
    start_date: "2027-01-14",
    end_date: "2027-02-02",
    sales_id: "u-001",
    updated_by: { id: "u-001", name: PERSON_NAMES[3] },
    leg_titles: tripCase(i).leg_titles,
    trip_title: tripCase(i).trip_title,
    duration_days: 20,
  };
}

// ── Notifications + audit ────────────────────────────────────────────────────
// AA-996 slice 5: one row per kind of target (case, invoice, payment, checks, supplier bookings, none), so the page
// shows the per-type icons, labels and "Open …" actions; long titles stay the widest case.
const NOTIFICATION_KINDS: [string, string, string, Record<string, unknown>][] = [
  ["trip_case.new_inquiry", "New inquiry from TripPlanner: Grand Indochina Discovery for a family of six", "trip_case", { code: "TC-000001" }],
  ["invoice.overdue", "TC-000022: 1,284,500,000 VND overdue since 2026-10-01 on INV-000004", "invoice", { invoice_number: "INV-000004", case_code: "TC-000022" }],
  ["payment.recorded", "PMT-000007 recorded on INV-000004: verify it", "payment", { ref: "PMT-000007", invoice_number: "INV-000004" }],
  ["trip_check.due", "TC-000010: Emergency contact of every traveller is overdue", "trip_case", { case_code: "TC-000010" }],
  ["supplier_booking.waiting", "TC-000010: Emerald Riverside Boutique Hotel and Spa has not answered SB-000003", "supplier_booking", { code: "SB-000003", case_code: "TC-000010" }],
  ["retention.held", "Retention held: booking.inbox_events", "retention", {}],
];
const NOTIFICATIONS: NotificationFeed = {
  items: NOTIFICATION_KINDS.map(([type, title, entity_type, data], i) => ({
    id: `n-${i}`,
    type,
    title,
    message: "Alexandra Catherine Montgomery-Whitfield asked for 20 days from 14 January 2027.",
    entity_type,
    entity_id: uuid("c", i),
    data,
    created_at: NOW,
    read: i > 1,
  })),
  next_before: null,
  unread_count: 2,
};

const ACTIVITY: SupplierActivity[] = [
  ["supplier_rate.created", "supplier_rate", "SUP-000001 · 2026-2027 Allotment and Static Net Rate Agreement · Emerald Riverside Boutique Hotel · Family Suite with River View", "Added rate 1,250,000.00 VND"],
  ["supplier_rate.deleted", "supplier_rate", "SUP-000001 · 2026 Allotment · Emerald · Family Suite", "Removed rate 7.00 VND"],
  ["supplier_contract.published", "supplier_contract", "2026-2027 Allotment, Static Net Rate and Long-Stay Promotion Agreement", "Published contract"],
  ["trip_case_version.superseded", "trip_case_version", "TC-000001 V1", "V1 superseded: V2 was sent"],
  ["supplier.updated", "supplier", "SUP-000001", "Changed contact e-mail"],
].map(([action, entity_type, entity_label, summary], i) => ({
  id: `a-${i}`,
  at: NOW,
  action,
  entity_type,
  entity_label,
  summary,
  actor: { id: "u-002", name: PERSON_NAMES[1] },
}));

// AA-1155 T7: the role editor (GET /booking/staff-roles). An owner view: two custom roles, one archived.
const STAFF_ROLE_CAPS = STAFF_ME.permissions;
const APPROVE_CLASS = (c: string) =>
  /\.approve(_[a-z0-9_]+)?$/.test(c) ||
  ["supplier.activate", "contract.publish", "stop_sale.approve", "payout.write", "payment.verify", "billing_config.write", "staff.admin"].includes(c);
// AA-1432: the tabs each standard role sees (GET /booking/role-tabs), as an admin opens the Roles page: both roles
// listed, a B2B desk list and a Product & operations list narrower than their capabilities.
const ROLE_TABS: RoleTabs = {
  tabs: [...TAB_IDS],
  roles: {
    sales: ["b2b-desk", "agency-bookings", "cases", "proposals", "departures", "trip-checks"],
    contracting: ["suppliers", "hotels", "services", "stop-sales", "add-ons", "pricing/workbench", "pricing/seasons",
      "catalog/trip-plans", "departures"],
  },
  listed: ["sales", "contracting"],
  configured: true,
  updated_at: CLOCK,
};

function staffRoles(): StaffRoles {
  const assignable = STAFF_ROLE_CAPS.filter((c) => !APPROVE_CLASS(c));
  const custom = (code: string, label: string, caps: string[], archived: boolean, holders: number) => ({
    code, label, based_on: "contracting", archived, capabilities: caps, holders,
    created_at: "2026-11-02T08:00:00Z", created_by: "u-001", updated_at: "2026-11-10T08:00:00Z", updated_by: "u-001",
  });
  return {
    builtin: ["admin", "sales", "contracting", "content_creator", "finance"].map((code, i) => ({
      code, capabilities: code === "admin" ? STAFF_ROLE_CAPS : assignable.slice(0, 6 + i * 3),
    })),
    custom: [
      custom("custom_quay_desk", "Quay desk", assignable.slice(0, 12), false, 2),
      custom("custom_lagoon_ops", "Lagoon operations", assignable.slice(4, 9), true, 0),
    ],
    capabilities: STAFF_ROLE_CAPS.map((name) => ({ name, assignable: !APPROVE_CLASS(name) })),
    can_edit: true,
  };
}

const AUDIT_TYPES = ["supplier_rate", "supplier_contract", "trip_case_version", "fx_rate", "pricing_rule", "hotel_room_type", "customer", "staff_user"];
// AA-1226: real-shaped ids (8-4-4-4-12) for the rows whose record and diff values the API names.
const AUDIT_ID = (i: number) => `1e629798-${pad(i % 10000, 4)}-4000-8000-${pad(i, 12)}`;
export const AUDIT_HOLD_ID = AUDIT_ID(9001);
const AUDIT_CASE_ID = AUDIT_ID(9002);
const AUDIT_SUPPLIER_ID = AUDIT_ID(9003);
const AUDIT_SUPPLIER_2 = AUDIT_ID(9004);
const AUDIT_UNNAMED_ID = AUDIT_ID(9005);
const AUDIT_BILL_ID = AUDIT_ID(9006);
const AUDIT_DEPARTURE_ID = AUDIT_ID(9007);
const AUDIT_STAFF_NAMED = AUDIT_ID(9008);
const AUDIT_STAFF_UNNAMED = AUDIT_ID(9009);
/** AA-1226: the kinds of rows the S300 audit found raw values in (an id-fragment label, ISO times in the summary, enum
 *  keys in a status move, foreign keys in a diff), then the long-text rows that measure the layout. */
function auditSpecialRows(): AuditLogItem[] {
  return [
    {
      id: "al-hold", at: NOW, actor: { type: "system", id: "system:bk_hold_expiry", name: null },
      action: "b2b_hold.released", entity_type: "b2b_hold", entity_id: AUDIT_HOLD_ID, entity_label: "hold 1e629798",
      summary: "B2B hold of 1 lines until 2026-12-03T00:12+00:00 released by the agency",
      before: { status: "active", expires_at: "2026-12-03T00:12:00+00:00", partner_id: AUDIT_SUPPLIER_2 },
      after: { status: "released", expires_at: "2026-12-03T00:12:00+00:00", partner_id: AUDIT_SUPPLIER_2 },
    },
    {
      id: "al-case", at: NOW, actor: { type: "system", id: "system:bk_lifecycle", name: null },
      action: "trip_case.status_changed", entity_type: "trip_case", entity_id: AUDIT_CASE_ID, entity_label: null,
      summary: "pre_departure -> on_trip (automatic: travel dates, 2026-12-01)",
      before: { status: "pre_departure" }, after: { status: "on_trip", start_date: "2026-12-01" },
    },
    {
      id: "al-supplier", at: NOW, actor: { type: "staff", id: "u-000", name: PERSON_NAMES[0] },
      action: "supplier_contract.updated", entity_type: "supplier_contract", entity_id: AUDIT_UNNAMED_ID, entity_label: null,
      summary: "Contract moved to another supplier",
      before: { supplier_id: AUDIT_SUPPLIER_ID, auto_renew: false, valid_to: "2027-03-31" },
      after: { supplier_id: AUDIT_UNNAMED_ID, auto_renew: true, valid_to: "2027-03-31" },
    },
    // S301 review: a bill entered against a departure (its name carries an ISO day), a case assignment whose summary
    // holds CIS user ids (one with no name), and a case confirmed from a hold (old summary with an id fragment).
    {
      id: "al-bill", at: NOW, actor: { type: "staff", id: "u-001", name: PERSON_NAMES[1] },
      action: "supplier_bill.created", entity_type: "supplier_bill", entity_id: AUDIT_BILL_ID, entity_label: "SB-000007 Lotus Travel",
      summary: "Entered SB-000007: Lotus Travel bill INV-77, 1250.00 USD, due 2026-12-20",
      before: null,
      after: { bill_number: "INV-77", currency: "USD", amount: "1250.00", due_date: "2026-12-20", departure_id: AUDIT_DEPARTURE_ID, lines: 1 },
    },
    {
      id: "al-assign", at: NOW, actor: { type: "staff", id: "u-002", name: PERSON_NAMES[2] },
      action: "trip_case.assigned", entity_type: "trip_case", entity_id: AUDIT_CASE_ID, entity_label: "TC-000042",
      summary: `sales: ${AUDIT_STAFF_UNNAMED} -> ${AUDIT_STAFF_NAMED}`,
      before: { role: "sales", staff_user_id: AUDIT_STAFF_UNNAMED },
      after: { role: "sales", staff_user_id: AUDIT_STAFF_NAMED },
    },
    {
      id: "al-confirm", at: NOW, actor: { type: "system", id: "system:bk_b2b", name: null },
      action: "trip_case.created", entity_type: "trip_case", entity_id: AUDIT_CASE_ID, entity_label: "TC-000042",
      summary: "Created TC-000042 (B2B, confirmed) from hold 1e629798",
      before: null,
      after: { channel: "b2b", status: "confirmed", hold_id: AUDIT_HOLD_ID, lines: 1 },
    },
  ];
}
export const AUDIT_NAMES: Record<string, string> = {
  [AUDIT_HOLD_ID]: "Lotus Travel · Ha Long Bay Overnight Cruise",
  [AUDIT_CASE_ID]: "TC-000042",
  [AUDIT_SUPPLIER_ID]: "Emerald Riverside Boutique Hotel and Spa",
  [AUDIT_SUPPLIER_2]: "Lotus Travel",
  [AUDIT_DEPARTURE_ID]: "Ha Long Bay Overnight Cruise · 2026-12-04",
  [AUDIT_STAFF_NAMED]: PERSON_NAMES[3],
};
function auditLogs(): CursorPage<AuditLogItem> & { names: Record<string, string> } {
  const special = auditSpecialRows();
  return {
    items: [
      ...special,
      ...range(50 - special.length).map((i) => ({
        id: `al-${i}`,
        at: NOW,
        actor: { type: "staff", id: `u-${pad(i % 4, 3)}`, name: `${PERSON_NAMES[i % 4]}` },
        action: `${AUDIT_TYPES[i % AUDIT_TYPES.length]}.updated`,
        entity_type: AUDIT_TYPES[i % AUDIT_TYPES.length],
        entity_id: uuid("a", i),
        entity_label:
          "SUP-000001 · 2026-2027 Allotment and Static Net Rate Agreement · Emerald Riverside Boutique Hotel and Spa · Family Suite with River View",
        summary: "Changed net amount from 1,150,000.00 VND to 1,250,000.00 VND and the season label to High season (Christmas, New Year and Tet)",
        before: { net_amount: "1150000.00" },
        after: { net_amount: "1250000.00" },
      })),
    ],
    next_before: "al-49",
    names: AUDIT_NAMES,
  };
}

const SUP_ID = uuid("1", 0);
const HOTEL_ID = uuid("2", 0);
const SVC_ID = uuid("3", 0);
const CONTRACT_ID = uuid("4", 0);

function supplier(i: number) {
  return {
    id: uuid("1", i),
    code: `SUP-${pad(i + 1)}`,
    company_name: `Vietnam Heritage Riverside Hospitality and Transport Joint Stock Company ${i}`,
    categories: ["hotel", "transport", "guide", "activity"] as SupplierList["items"][number]["categories"],
    website: "https://www.example-very-long-supplier-domain-name.test/en/partners",
    internal_notes: "Pays on 30 days net; ask for the long-stay discount table every season.",
    contact_name: "Nguyen Thi Thanh Huong-Phuong",
    contact_title: "Senior Sales and Contracting Manager",
    contact_email: "reservations.contracting.department@example-very-long-supplier-domain-name.test",
    contact_phone: "+84 235 3912 345 ext 1024",
    address: "123 Tran Hung Dao Street, Minh An Ward",
    region: "Quang Nam",
    postal_code: "560000",
    destination_id: PLACE.id,
    destination: PLACE,
    country_code: "VN",
    country_name: "Vietnam",
    status: (i % 3 ? "active" : "inactive") as "active" | "inactive",
    contracts_in_force: 3,
    created_by: "u-001",
    updated_by: "u-001",
    created_at: EARLIER,
    updated_at: NOW,
  };
}

function contract(i: number, status: SupplierContract["status"], phase: SupplierContract["phase"]): SupplierContract {
  return {
    id: i === 0 ? CONTRACT_ID : uuid("4", i),
    supplier_id: SUP_ID,
    title: `2026-2027 Allotment, Static Net Rate and Long-Stay Promotion Agreement ${i}`,
    reference: "VHR/CTR/2026/000123-AMEND-02",
    valid_from: "2026-01-01",
    valid_to: "2027-03-31",
    currency: "VND",
    payment_terms: "30 days net from the invoice date",
    cancellation_policy: "Free until 7 days before arrival",
    notes: null,
    status,
    phase,
    created_by: "u-002",
    created_by_name: PERSON_NAMES[1],
    updated_by: "u-002",
    updated_by_name: PERSON_NAMES[1],
    published_by: status === "draft" ? null : "u-003",
    published_by_name: status === "draft" ? null : PERSON_NAMES[2],
    published_at: status === "draft" ? null : NOW,
    expired_by: null,
    expired_by_name: null,
    expired_at: null,
    created_at: EARLIER,
    updated_at: NOW,
    has_cancellation_tiers: i !== 1, // AA-1486: the draft has none, so its publish asks for a reason
  };
}

const CONTRACTS = [
  contract(0, "published", "in_force"),
  contract(1, "draft", "draft"),
  contract(2, "published", "upcoming"),
  contract(3, "published", "ended"),
  contract(4, "expired", "expired"),
];

function rate(i: number, service: boolean): SupplierRate {
  return {
    id: uuid("5", i + (service ? 100 : 0)),
    contract_id: CONTRACT_ID,
    contract_title: "2026-2027 Allotment, Static Net Rate and Long-Stay Promotion Agreement",
    contract_status: i % 2 ? "draft" : "published",
    supplier_id: SUP_ID,
    hotel_room_type_id: service ? null : `rt-${i % 3}`,
    room_type_name: service ? null : `Family Suite with River View and Private Balcony ${i % 3}`,
    hotel_id: service ? null : HOTEL_ID,
    hotel_code: service ? null : "HTL-000001",
    hotel_name: service ? null : "Emerald Riverside Boutique Hotel and Spa Hoi An",
    service_id: service ? SVC_ID : null,
    service_code: service ? "SVC-000001" : null,
    service_title: service ? "Private Hoi An Ancient Town Walking Tour with Lantern Making Workshop" : null,
    season: "High season (Christmas, New Year and Tet holiday peak)",
    valid_from: "2026-12-20",
    valid_to: "2027-02-15",
    unit: service ? "person" : "room_night",
    meal_plan: service ? null : "BB",
    pax_min: 1,
    pax_max: 12,
    net_amount: "12500000.00",
    currency: "VND",
    notes: "Extra bed 450,000 VND per night; children under 6 stay free sharing existing bedding.",
    in_force: i % 2 === 0,
    created_by: "u-002",
    updated_by: null,
    created_at: EARLIER,
    updated_at: NOW,
  };
}

function supplyBase(i: number) {
  return {
    supplier_id: SUP_ID,
    supplier_code: "SUP-000001",
    supplier_name: "Vietnam Heritage Riverside Hospitality and Transport Joint Stock Company",
    supplier_status: "active" as const,
    destination_id: PLACE.id,
    destination: PLACE,
    country_code: "VN",
    country_name: "Vietnam",
    internal_notes: null,
    status: (i % 4 ? "active" : "inactive") as "active" | "inactive",
    rates_in_force: 12,
    created_by: "u-001",
    updated_by: "u-001",
    created_at: EARLIER,
    updated_at: NOW,
  };
}

const CIS_CONTENT: SupplyContent = {
  content_status: "published",
  content_version: 12,
  description:
    "A heritage riverside hotel a short walk from the Old Town lanes, with a saltwater pool shaded by frangipani, bicycles to borrow and a quiet garden terrace where breakfast is served until late morning.",
  highlights: ["Riverside garden terrace and saltwater pool", "Ten minutes on foot to the Japanese Covered Bridge", "Bicycles to borrow"],
  photo_urls: [],
  edit_url: "/admin/supply-content/5b0d1c7e-2f4a-4c55-9a43-7f1f0c2b9e10",
  // AA-1040: the CIS 366 mark (a staff edit of the writer's draft) — the panel shows the "AI-assisted" badge
  ai: { ai_generated: true, generator: "Adventure Asia supply content writer", model: null, generated_at: "2026-10-02T03:00:00+00:00", human_edited: true },
};

function supplyMedia(i: number, entity: "hotel" | "service"): SupplyMedia {
  return {
    id: `m-${i}`,
    entity_type: entity,
    entity_id: HOTEL_ID,
    content_type: "image/jpeg",
    bytes: 2_950_000 - i * 400_000,
    width: 4032,
    height: 3024,
    sha256: "0".repeat(64),
    usage_rights: i !== 1,
    status: "active",
    uploaded_by: { id: "u-001", name: "Nguyen Thi Bich Ngoc Contracting" },
    updated_by: "u-001",
    created_at: "2026-09-28T09:30:00+00:00",
    updated_at: "2026-09-28T09:30:00+00:00",
    url: null,
  };
}

function hotel(i: number): Hotel {
  return {
    ...supplyBase(i),
    id: i === 0 ? HOTEL_ID : uuid("2", i),
    code: `HTL-${pad(i + 1)}`,
    name: `Emerald Riverside Boutique Hotel and Spa Hoi An ${i}`,
    hotel_style: "Boutique heritage riverside resort",
    // Dev has hotels without a star rating ("—") and without a CIS place (country only).
    star_rating: i % 5 === 4 ? null : 3 + (i % 3),
    ...(i % 6 === 5 ? { destination_id: null, destination: null } : {}),
    address: "123 Tran Hung Dao Street, Minh An Ward",
    latitude: "15.8771",
    longitude: "108.3260",
    check_in_time: "14:00",
    check_out_time: "12:00",
    amenities: ["Pool", "Spa", "Airport transfer"],
    links: [],
    room_type_count: 6,
    // The photo grid (S254 Figma audit #19): most hotels have supplier photos, some none (the neutral tile).
    photo_count: i % 4 === 3 ? 0 : 1 + (i % 3) * 6,
    cover_photo_url: i % 4 === 3 ? null : `https://signed.example/supply-media/hotel/${uuid("2", i)}/cover.jpg`,
  };
}

function roomType(i: number): RoomType {
  return {
    id: `rt-${i}`,
    hotel_id: HOTEL_ID,
    name: `Family Suite with River View and Private Balcony ${i}`,
    max_occupancy: 4,
    bed_types: ["King", "Twin"],
    internal_notes: null,
    status: "active",
    rates_in_force: 3,
  };
}

function service(i: number): Service {
  return {
    ...supplyBase(i),
    id: i === 0 ? SVC_ID : uuid("3", i),
    code: `SVC-${pad(i + 1)}`,
    service_type: (["activity", "transfer", "guide", "entrance", "meal"] as const)[i % 5],
    title: `Private Hoi An Ancient Town Walking Tour with Lantern Making Workshop ${i}`,
    unit: (["person", "group", "vehicle", "day"] as const)[i % 4],
    source_system: i % 2 ? "cis" : null,
    source_id: i % 2 ? `tour-${i}` : null,
    max_group_size: 12,
    duration_minutes: 240,
    inclusions: ["Guide", "Entrance fees", "Bottled water"],
  };
}

function page<T>(items: T[], total = 137): Page<T> & OffsetPage<T> {
  return { items, total, limit: ROWS, offset: 0 };
}

// ── Pricing ──────────────────────────────────────────────────────────────────
const person = (id: string, i: number) => ({ id, name: PERSON_NAMES[i % 4] });
// S280 (bk-058): a pending row shows Reject to this viewer (not its maker); no row is closed.
const closeFields = (status: string) => ({
  can_reject: status === "pending",
  can_withdraw: false,
  closed_by: null,
  closed_at: null,
  close_reason: null,
});
const FX_ROWS: [FxRateRow["status"], string, string][] = [
  ["pending", "VND", "25432.500000"],
  ["in_force", "VND", "25410.000000"],
  ["in_force", "THB", "33.875000"],
  ["in_force", "IDR", "16250.000000"],
  ["scheduled", "KHR", "4105.250000"],
  ["superseded", "LAK", "21875.125000"],
  ["superseded", "MMK", "2099.987654"],
];
const FX: PolicyList<FxRateRow> = {
  today: "2026-10-23",
  items: FX_ROWS.map(([status, currency, rate_per_usd], i) => ({
    id: `fx-${i}`,
    status,
    created_by: person("u-002", 1),
    created_at: NOW,
    approved_by: status === "pending" ? null : person("u-003", 2),
    approved_at: status === "pending" ? null : NOW,
    can_approve: status === "pending",
    day_passed: false,
    ...closeFields(status),
    currency,
    rate_per_usd,
    buffer_pct: "0.0150",
    as_of: "2026-09-28",
    source: "Vietcombank published sell rate, 08:30 ICT, checked against the State Bank of Vietnam reference rate",
  })),
};
const CANCELLATION_POLICIES: PolicyList<CancellationPolicyRow> = {
  today: "2026-10-23",
  items: (
    [
      ["pending", null, "2026-12-01"],
      ["in_force", null, "2026-01-01"],
      ["in_force", "invented-tour-0042", "2026-03-01"],
    ] as const
  ).map(([status, sourceId, validFrom], i) => ({
    id: `cx-${i}`,
    status,
    created_by: person("u-002", 1),
    created_at: NOW,
    approved_by: status === "pending" ? null : person("u-003", 2),
    approved_at: status === "pending" ? null : NOW,
    can_approve: status === "pending",
    day_passed: false,
    ...closeFields(status),
    channel: "b2b",
    trip_plan_id: sourceId ? uuid("6", 3) : null,
    source_id: sourceId,
    valid_from: validFrom,
    title: sourceId ? "Invented river cruise terms" : "B2B FIT cancellation scale",
    tiers: [
      { min_days: 31, fee_pct: "0" },
      { min_days: 22, fee_pct: "10" },
      { min_days: 15, fee_pct: "25" },
      { min_days: 8, fee_pct: "50" },
      { min_days: 2, fee_pct: "75" },
      { min_days: 0, fee_pct: "100" },
    ],
    note: null,
  })),
};
const RULES: PolicyList<PricingRuleRow> = {
  today: "2026-10-23",
  items: (
    [
      ["pending", "b2c_tailor_made"],
      ["in_force", "b2c_tailor_made"],
      ["in_force", "b2b"],
      ["scheduled", "fixed_departure"],
      ["superseded", "b2c_tailor_made"],
    ] as const
  ).map(([status, channel], i) => ({
    id: `r-${i}`,
    status,
    created_by: person("u-002", 1),
    created_at: NOW,
    approved_by: status === "pending" ? null : person("u-003", 2),
    approved_at: status === "pending" ? null : NOW,
    can_approve: status === "pending",
    day_passed: false,
    ...closeFields(status),
    channel,
    target_margin: "0.30",
    floor_margin: "0.18",
    peak_uplift_pts: "0.05",
    card_fee_pct: "0.03",
    valid_from: "2026-10-01",
    note: "Peak season uplift agreed with sales for the Christmas, New Year and Tet period across all channels",
    // AA-1073 rest (bk-17): the widest Margin cell (child + infant line and the early-booking line) on the b2b row,
    // the early-booking line alone on the fixed departure row. The b2b row also has the RRP markup under its card fee.
    ...(channel === "b2b" ? { rrp_markup_pct: "0.2500", child_pct: "0.5000", infant_flat_usd: "120.00", early_days: 120, early_discount_pts: "0.0250" } : {}),
    ...(channel === "fixed_departure" ? { early_days: 60, early_discount_pts: "0.0500" } : {}),
  })),
};

// ── Agency tiers (AA-1030) ───────────────────────────────────────────────────
const TIER_LABEL: Record<string, string> = { standard: "Standard", silver: "Silver", gold: "Gold" };
const AGENCY_TIERS: TierList = {
  today: "2026-10-23",
  b2b_rule: { target_margin: "0.1500", floor_margin: "0.1000", card_fee_pct: "0.0300", valid_from: "2026-10-14", rrp_markup_pct: "0.2500" },
  items: (
    [
      ["standard", "0.0000", "0.1500", false, 14, 0],
      ["silver", "0.0300", "0.1246", false, 6, 1],
      ["gold", "0.0600", "0.0977", true, 3, 0],
    ] as const
  ).map(([code, discount, margin, below, partners, pending], i) => ({
    code,
    label: TIER_LABEL[code],
    sort_order: (i + 1) * 10,
    partners,
    discount_in_force: discount,
    pending,
    margin_after_discount: margin,
    below_floor: below,
  })),
};
const TIER_DISCOUNTS: Listed<TierDiscountRow> = {
  today: "2026-10-23",
  items: (
    [
      ["pending", "silver", "0.0400"],
      ["in_force", "gold", "0.0600"],
      ["in_force", "silver", "0.0300"],
      ["in_force", "standard", "0.0000"],
    ] as const
  ).map(([status, tier, discount], i) => ({
    id: `td-${i}`,
    status,
    created_by: person("u-002", 1),
    created_at: NOW,
    approved_by: status === "pending" ? null : person("u-003", 2),
    approved_at: status === "pending" ? null : NOW,
    can_approve: status === "pending",
    tier_code: tier,
    tier_label: TIER_LABEL[tier],
    discount_pct: discount,
    valid_from: "2026-10-01",
    note: "Starting value from the business decision page, to review after the first three agency contracts",
  })),
};
const AGENCY_NAMES = ["Lotus Lantern Travel", "Heron Coast Journeys", "Blue Bamboo Holidays", "Northern Pass Tours"];
function partnerTerms(i: number): PartnerTerms {
  const tier = (["standard", "silver", "gold"] as const)[i % 3];
  const discount = AGENCY_TIERS.items[i % 3].discount_in_force;
  const card = i === 2 ? "0.0450" : null;
  return {
    id: `pt-${i}`,
    tenant_id: `t-${i}`,
    agency_name: `${AGENCY_NAMES[i % AGENCY_NAMES.length]} ${i + 1}`,
    status: i === 5 ? "suspended" : "active",
    billing_currency: "USD",
    projected: true,
    tier_code: tier,
    tier_label: TIER_LABEL[tier],
    tier_discount: discount,
    card_discount: card,
    plan_cards: i === 2 ? 2 : 0,
    effective_discount: card ?? discount,
  };
}
// AA-1030 G3: an agency tariff, six pax bands x two windows of four invented tours (long titles), one row unpriced.
// AA-1189 D2: one agency's assortment (a country denied, one tour allowed back, one rule waiting for a second person).
const ASSORTMENT_RULES: AssortmentRule[] = [
  ["as-1", "country", "VN", null, "deny", "in_force"],
  ["as-2", "trip_plan", null, "tour-2", "allow", "in_force"],
  ["as-3", "country", "LA", null, "deny", "pending"],
].map(([id, scope, country, tour, effect, status]) => ({
  id: id as string,
  status: status as AssortmentRule["status"],
  created_by: { id: "staff-2", name: "Linh Tran" },
  created_at: "2026-10-22T09:00:00Z",
  approved_by: status === "pending" ? null : { id: "staff-1", name: "Minh Pham" },
  approved_at: status === "pending" ? null : "2026-10-22T10:00:00Z",
  can_approve: status === "pending",
  self_approval: false,
  owner_self_approved: false,
  partner_id: "pt-1",
  agency_name: "Heron Coast Journeys 2",
  scope: scope as AssortmentRule["scope"],
  country_code: country as string | null,
  trip_plan_id: tour ? "plan-2" : null,
  source_id: tour as string | null,
  effect: effect as AssortmentRule["effect"],
  note: null,
}));
const ASSORTMENT_PREVIEW: AssortmentPreview = {
  partner: { id: "pt-1", agency_name: "Heron Coast Journeys 2", status: "active" },
  mode: "all",
  restricted: true,
  countries: [{ country_code: "VN", effect: "deny" }],
  tours: [{ source_system: "cis", source_id: "tour-2", effect: "allow" }],
  catalog_tours: 40,
  offered_tours: 31,
  // S300: the catalog title; the last one has none (the page shows the fallback text).
  hidden: range(9).map((i) => ({
    source_id: `tour-vn-${i + 1}`,
    title: i === 8 ? null : `Invented Vietnam tour ${i + 1} — ${i + 3} Days`,
    country_code: "VN",
    reason: "country_denied" as const,
  })),
  hidden_truncated: false,
};

const TARIFF_BANDS: [number, number | null][] = [[1, 1], [2, 2], [3, 4], [5, 6], [7, 10], [11, null]];
const TARIFF: PartnerTariff = {
  partner: { id: "pt-1", agency_name: "Heron Coast Journeys 2", status: "active", billing_currency: "USD", tier_code: "silver", tier_label: "Silver" },
  currency: "USD",
  priced_on: "2026-10-23",
  basis: "per_person_band_min_twin_share",
  tier_code: "silver",
  fx: { base_currency: "USD", quote_currency: "USD", rate_per_usd: "1", rate_date: "2026-10-23", source: "base" },
  items: range(4).flatMap((t) =>
    ["2027-01-01", "2027-04-01"].flatMap((from, w) =>
      TARIFF_BANDS.map(([min, max], b) => {
        const each = 420 - b * 35 + w * 20 + t * 15;
        return {
          tour: { source_system: "cis" as const, source_id: `tour-${t}` },
          title: `Invented Highlands and Hidden Lagoons Discovery Journey ${t + 1}`,
          country: "Invented Land",
          duration_days: 4 + t,
          season: w ? "Green season (shoulder months)" : "High",
          valid_from: from,
          valid_to: w ? "2027-09-30" : "2027-03-31",
          pax_min: min,
          pax_max: max,
          priced_for_pax: min,
          priced_for_date: from,
          price: { amount: `${each * min}.00`, currency: "USD" },
          price_per_person: { amount: `${each}.00`, currency: "USD" },
          agency_discount_pct: t === 2 ? "0.0800" : "0.0300",
          rate_card_id: t === 2 ? "card-1" : null,
          rrp_per_person: { amount: `${Math.ceil((each * 1.25) / 5) * 5}.00`, currency: "USD" },
        };
      }),
    ),
  ),
  unpriced: [
    {
      tour: { source_system: "cis", source_id: "tour-9" },
      title: "Invented Coastal Villages by Bicycle",
      season: null,
      valid_from: "2027-01-01",
      valid_to: "2027-06-30",
      pax_min: 1,
      pax_max: 1,
      reason: "no rate in force on 2027-01-01 for 1 per room",
    },
  ],
  truncated: false,
};
// ── Price readiness (AA-1029) ───────────────────────────────────────────────
// Every status, long titles, a plan out of the catalog, a missing FX and a long list of components without a rate.
// AA-1091 (bk-050): Pricing → Policy. A few parameters with the seed in force, one pending change a second person may
// approve, one scheduled change, one draft of the viewer's own and one parameter stored for a later step.
function policyVersion(key: string, no: number, value: ParamVersion["value"], over: Partial<ParamVersion> = {}): ParamVersion {
  return {
    id: uuid("9", no * 100 + key.length), key, version_no: no, value, unit: null, effective_from: "2026-01-01",
    reason: "Approved policy answer for the tariff year", replaces_id: null, diff: null, status: "in_force",
    created_by: { id: "seed:bk-050", name: null }, created_at: EARLIER, submitted_at: EARLIER,
    approved_by: { id: "tech lead S278", name: null }, approved_at: EARLIER, rejected_by: null, rejected_at: null,
    reject_reason: null, withdrawn_at: null, can_submit: false, can_withdraw: false, can_approve: false, ...over,
  };
}
function policyParam(
  key: string, type: PolicyParam["type"], unit: string | null, value: ParamVersion["value"], over: Partial<PolicyParam> = {},
): PolicyParam {
  const current = policyVersion(key, 1, value, { unit });
  return {
    key, type, unit, question: "Q2", approver: "pricing", label: key, help: "What this value does for new quotes and tariffs.",
    in_use: true, section: "quotes", not_enforced_reason: null, minimum: type === "integer" || type === "decimal" ? "1" : null, maximum: type === "integer" || type === "decimal" ? "30" : null,
    choices: [], current, scheduled: [], open: null, history: [current], can_approve_group: true, guide: POLICY_GUIDE, ...over,
  };
}
// AA-1096 l23: every parameter carries its operator's guide (invented text; the real one is backend policy_guides.py).
const POLICY_GUIDE = {
  en: {
    what: "What this value controls on the quotes and tariffs staff send, and where the effect shows.",
    raise: "The effect and the risk of a higher value, in the words of the pricing team.",
    lower: "The effect and the risk of a lower value, in the words of the pricing team.",
    when: "The signal that says this value should change now, for example many expired quotes.",
    example: "Starting value: the approved value, said in plain words.",
  },
  vi: {
    what: "Giá trị này điều chỉnh gì trên báo giá và biểu giá, và tác dụng hiện ở đâu.",
    raise: "Tác dụng và rủi ro khi tăng giá trị này.",
    lower: "Tác dụng và rủi ro khi giảm giá trị này.",
    when: "Dấu hiệu cho biết nên đổi giá trị này, ví dụ nhiều báo giá hết hạn.",
    example: "Giá trị được duyệt ban đầu, nói bằng lời thường.",
  },
};
const POLICY_PENDING = policyVersion("quote_validity_days", 2, 10, {
  status: "pending", unit: "days", effective_from: "2026-10-23", reason: "Shorter quotes in the high season",
  diff: { from: 14, to: 10 }, created_by: { id: "u-2", name: PERSON_NAMES[1] }, approved_by: null, approved_at: null, can_approve: true,
});
const POLICY: PolicyListing = {
  today: "2026-10-23",
  pending: 1,
  items: [
    policyParam("tariff_year_start", "month_day", "MM-DD", "11-01", { in_use: false, question: "Q1", not_enforced_reason: "The feature that reads this value is not built yet." }),
    policyParam("quote_validity_days", "integer", "days", 14, { open: POLICY_PENDING }),
    // S280: another maker's draft (Discard for the approver group) and a cross-parameter bound.
    policyParam("quote_validity_festive_days", "integer", "days", 3, {
      in_use: false, not_enforced_reason: "The feature that reads this value is not built yet.", not_enforced_reason_vi: "Tính năng đọc giá trị này chưa được xây dựng.",
      cross_bound: { relation: "lte", key: "quote_validity_days" },
      open: policyVersion("quote_validity_festive_days", 2, 5, {
        status: "draft", unit: "days", effective_from: "2026-11-20", submitted_at: null, approved_by: null, approved_at: null,
        created_by: { id: "u-3", name: PERSON_NAMES[2] }, can_discard: true,
      }),
    }),
    policyParam("surcharge_causes", "codes", null, ["fx", "tax"], { approver: "finance", in_use: false, section: "surcharges", not_enforced_reason: "The feature that reads this value is not built yet.", choices: ["fuel", "fx", "tax"], can_approve_group: false }),
    policyParam("surcharge_fx_threshold_pct", "decimal", "%", "5", {
      approver: "finance", in_use: false, section: "surcharges", not_enforced_reason: "The feature that reads this value is not built yet.", can_approve_group: false,
      scheduled: [policyVersion("surcharge_fx_threshold_pct", 2, "4", { status: "scheduled", effective_from: "2026-12-01", unit: "%" })],
    }),
    policyParam("provisional_cis_ref_quotable", "boolean", null, false, { in_use: false, section: "prices", question: "Q12", not_enforced_reason: "The feature that reads this value is not built yet." }),
    policyParam("b2b_hold_extend_hours", "integer", "hours", 72, {
      section: "holds", maximum: "720",
      open: policyVersion("b2b_hold_extend_hours", 2, 48, {
        status: "draft", unit: "hours", effective_from: "2026-11-01", submitted_at: null, approved_by: null, approved_at: null,
        created_by: { id: STAFF_ME.cis_user_id, name: STAFF_ME.name }, can_submit: true, can_withdraw: true,
      }),
    }),
    policyParam("gala_dinner_days", "month_days", "MM-DD", ["12-24", "12-31"], { in_use: false, section: "prices", question: "Q7", not_enforced_reason: "The feature that reads this value is not built yet." }),
    policyParam("agency_currency_by_country", "currency_map", null, { "*": "USD", VN: "VND" }, { approver: "finance", in_use: false, section: "payments", not_enforced_reason: "The feature that reads this value is not built yet." }),
    policyParam("b2b_hold_hours", "integer", "hours", 48, { section: "holds" }),
    policyParam("b2b_rehold_limit_per_day", "integer", "holds", 3, { section: "holds" }),
    policyParam("b2b_on_request_answer_business_days", "integer", "business days", 1, { section: "desk" }),
    policyParam("b2b_child_age_max", "integer", "years", 11, { section: "travellers" }),
    policyParam("departure_decision_days_default", "integer", "days", 21, { section: "departures" }),
    policyParam("pre_departure_days", "integer", "days", 14, { section: "operations" }),
    policyParam("agency_reminder_steps_days", "integers", "days", [1, 7, 14], { approver: "finance", section: "agency_billing" }),
    policyParam("rounding_increment_by_currency", "amount_map", null, { AUD: "5", EUR: "5", GBP: "5", SGD: "5", USD: "5" }, {
      section: "rounding", choices: ["AUD", "EUR", "GBP", "SGD", "USD"],
    }),
    // AA-1320: the value types the page's typed editors need that no parameter above has (an amount per service type has
    // lower-case keys; one code; domain names; traveller bands).
    policyParam("child_price_pct_by_service_type", "amount_map", "%", { activity: "75", entrance: "50", guide: "100", meal: "60", transfer: "100" }, {
      section: "travellers", minimum: "0", maximum: "100", choices: ["activity", "entrance", "guide", "meal", "transfer"],
    }),
    policyParam("hotel_night_default_board", "code", null, "BB", { section: "hotels", choices: ["BB", "FB", "HB", "RO"] }),
    policyParam("b2b_cancel_fee_rule", "code", null, "max_policy_or_supplier", {
      section: "payments", approver: "finance", choices: ["max_policy_or_supplier", "supplier_plus_policy"], can_approve_group: false,
    }),
    // staff role codes, and a country map nobody has set yet
    policyParam("contract_expiry_mail_roles", "codes", null, ["admin", "contracting"], {
      section: "operations", choices: ["admin", "contracting", "content_creator", "finance", "sales"],
    }),
    policyParam("agency_currency_unset", "currency_map", null, {}, { section: "payments", current: null, history: [] }),
    policyParam("free_mail_domains", "domains", null, ["mail.example", "post.example"], { section: "hotels" }),
    policyParam("price_pax_bands", "pax_bands", "travellers", [[1, 1], [2, 2], [3, 4], [5, 7], [8, null]], { section: "prices", minimum: "1", maximum: "60" }),
    policyParam("retention_job_failed_days", "integer", "days", 90, { approver: "admin", section: "retention", can_approve_group: false }),
  ],
};

const READINESS_CYCLE: ReadinessStatus[] = [
  "no_components",
  "missing_rates",
  "priced",
  "no_components",
  "hand_priced",
  "missing_fx",
  "no_components",
  "inactive_component",
];
function readinessItem(i: number): ReadinessItem {
  const status = READINESS_CYCLE[i % READINESS_CYCLE.length];
  const priced = status === "priced" || status === "hand_priced";
  const unrated =
    status === "missing_rates"
      ? range(5).map((c) => ({
          day_no: c + 1,
          kind: c % 2 ? ("service" as const) : ("hotel" as const),
          code: c % 2 ? `SVC-00${4200 + c}` : `HTL-00${3100 + c}`,
          room_type: c % 2 ? null : "Superior Garden View Twin with Balcony",
          supplier_code: `SUP-00${1100 + c}`,
        }))
      : [];
  return {
    tour_key: `aa000000-0000-4000-8000-${String(i).padStart(12, "0")}`,
    title: i === 9 ? null : `Invented Highlands and Hidden Lagoons Discovery Journey ${i + 1}`,
    country: ["Invented Land", "Lake Country of the North", "Coastland"][i % 3],
    duration_days: 3 + (i % 12),
    in_catalog: i !== 9,
    catalog_state: i === 9 ? ("paused" as const) : ("served" as const),
    sellable: i % 4 === 0,
    status,
    reason: priced ? (status === "hand_priced" ? "no_components" : null) : status,
    components: status === "no_components" ? 0 : 6 + (i % 5),
    components_without_rate: unrated,
    missing_fx: status === "missing_fx" ? ["VND", "THB"] : [],
    computed_rows: status === "priced" ? 12 : 0,
    hand_rows: status === "hand_priced" ? 2 : 0,
    hand_rows_expired: i % 7 === 0 ? 1 : 0,
    from_price: priced ? { amount: `${1235 + i * 10}.00`, currency: "USD", season: "Green season (shoulder months)" } : null,
    pending_recompute: false,
    note: null,
    // AA-1149: the worst-case "Can operate" cell: blocked with long reasons, more than shown, every third row.
    operable:
      i % 3 === 0
        ? {
            status: "blocked" as const,
            findings: range(3).map((n) => ({
              rule: "N2" as const,
              level: "block" as const,
              key: `N2:day:${n + 1}:HTL-00${3100 + n}`,
              detail: `day ${n + 1}: HTL-00${3100 + n} Superior Garden View Twin with Balcony has no published rate in the next 365 days`,
              overridable: false,
              covered: false,
            })),
            findings_total: 7,
            exception_until: null,
          }
        : { status: "ready" as const, findings: [], findings_total: 0, exception_until: null },
  };
}
const READINESS_ITEMS = range(ROWS).map(readinessItem);
const READINESS: PriceReadiness = {
  today: "2026-10-23",
  horizon_to: "2027-10-23",
  rules: ["b2b", "fixed_departure"],
  fx_currencies: ["EUR", "THB"],
  summary: {
    total: 892,
    by_status: { priced: 41, hand_priced: 12, missing_rates: 96, missing_fx: 8, no_rule: 0, no_components: 731, inactive_component: 4 },
    by_operable: { ready: 40, warnings: 6, blocked: 840, exception: 6 },
    by_country: ["Invented Land", "Lake Country of the North", "Coastland"].map((country, i) => ({
      country,
      total: 300 - i * 4,
      priced: 14,
      hand_priced: 4,
      missing_rates: 32,
      missing_fx: 3,
      no_rule: 0,
      no_components: 245 - i * 4,
      inactive_component: 2,
    })),
  },
  items: READINESS_ITEMS,
  degraded: [],
};
// ── Price setup workbench (AA-1091) ─────────────────────────────────────────
// The readiness rows with every check, a provisional price, a long CIS reference text and every next step.
const STEP_OF: Record<string, NextStep> = {
  no_components: "add_components",
  inactive_component: "fix_inactive",
  missing_rates: "load_rates",
  missing_fx: "approve_fx",
  no_rule: "approve_rule",
};
function workbenchItem(r: ReadinessItem, i: number): WorkbenchItem {
  const priced = r.status === "priced" || r.status === "hand_priced";
  const next: NextStep =
    r.in_catalog === false ? "not_served" : (STEP_OF[r.reason ?? ""] ?? (r.sellable ? "done" : "make_sellable"));
  const provisional = !priced && i % 3 === 0;
  const checks = {
    components: { ok: r.components > 0, count: r.components },
    rates: { ok: r.components > 0 && !r.components_without_rate.length, rated: r.components - r.components_without_rate.length, total: r.components },
    fx: { ok: !r.missing_fx.length, missing: r.missing_fx },
    rule: { ok: true },
    price: { ok: priced, kind: r.computed_rows ? ("rates" as const) : r.hand_rows ? ("hand" as const) : provisional ? ("provisional" as const) : null },
    sellable: { ok: r.sellable },
    departures: { ok: i % 2 === 0, count: i % 2 === 0 ? 4 + i : 0, next: i % 2 === 0 ? "2026-12-01" : null },
    // AA-1369: every fifth tour's CIS inclusions disagree with its priced nights and meals (long reason, both ways).
    inclusions:
      i % 5 === 2
        ? {
            ok: false,
            compared: true,
            reasons: [
              { code: "inclusion_not_priced" as const, item: "dinner" as const, reason: "The CIS inclusions mention dinner, but no priced hotel night includes dinner (HB, FB or AI) and no dinner service is priced" },
              { code: "priced_not_included" as const, item: "hotel" as const, reason: "A hotel is priced (4 hotel nights), but the CIS inclusions do not mention it" },
            ],
          }
        : { ok: true, compared: r.components > 0, reasons: [] },
  };
  return {
    ...r,
    checks,
    missing: (Object.keys(checks) as (keyof typeof checks)[]).filter((k) => !checks[k].ok),
    next_step: next,
    reference: i % 4 === 1 ? { raw: "from USD 1,450 per person sharing a twin room, single supplement on request", amount: "1450.00", currency: "USD", reviewed: false } : null,
    provisional: provisional ? { amount: `${980 + i}.00`, currency: "USD", from_reference: true } : null,
    supplier_price: priced,
  };
}
const WORKBENCH_ITEMS = READINESS_ITEMS.map(workbenchItem);
// A tour's hotels and services and the suggestions from its itinerary: long names, every need status, alternatives.
function planComponents(key: string): PlanComponents {
  return {
    trip_plan_id: uuid("p", 1),
    source_id: key,
    items: [
      { component_id: `rt:${uuid("r", 1)}`, kind: "hotel_room", day_no: 1, hotel_room_type_id: uuid("r", 1), service_id: null, label: "HTL-003101 Invented Lagoon Riverside Boutique Retreat · Superior Garden View Twin", active: true, meal_plan: "HB" },
      { component_id: `sv:${uuid("s", 2)}`, kind: "guide", day_no: 1, hotel_room_type_id: null, service_id: uuid("s", 2), label: "SVC-004202 Invented English-speaking guide, full day", active: false, meal_plan: null },
    ],
  };
}
function candidate(i: number, kind: string, hotel: boolean): SuggestionCandidate {
  return {
    kind: hotel ? "hotel_room" : kind,
    hotel_room_type_id: hotel ? uuid("r", 10 + i) : null,
    service_id: hotel ? null : uuid("s", 10 + i),
    code: hotel ? `HTL-00${3110 + i}` : `SVC-00${4210 + i}`,
    label: hotel ? `HTL-00${3110 + i} Invented Hidden Lagoon Lodge ${i + 1} · Deluxe Twin` : `SVC-00${4210 + i} Invented ${kind} of the valley ${i + 1}`,
    room_type: hotel ? "Deluxe Twin" : null,
    room_types: hotel ? [{ id: uuid("r", 10 + i), name: "Deluxe Twin" }, { id: uuid("r", 20 + i), name: "Family room with lagoon view" }] : [],
    supplier_code: `SUP-00${1100 + i}`,
    score: [0.95, 0.4, 0.2][i] ?? 0.2,
    confidence: (["high", "medium", "low"] as const)[i] ?? "low",
    reasons: ["named in the day's text", "at the night's place in CIS (Invented Lagoon Town)", "in Invented Land"].slice(0, 3 - i),
  };
}
function suggestions(key: string): ComponentSuggestions {
  const need = (kind: string, status: "suggested" | "covered" | "unmatched") => ({
    kind,
    keywords: kind === "hotel" ? [] : [kind === "meal" ? "lunch" : kind],
    place: "Invented Lagoon Town",
    status,
    current: status === "covered" ? [{ day_no: 1, kind, label: "SVC-004202 Invented English-speaking guide, full day" }] : [],
    suggestion: status === "suggested" ? candidate(0, kind, kind === "hotel") : null,
    alternatives: status === "suggested" ? [candidate(1, kind, kind === "hotel"), candidate(2, kind, kind === "hotel")] : [],
  });
  return {
    tour_key: key,
    title: "Invented Highlands and Hidden Lagoons Discovery Journey 1",
    country: "Invented Land",
    duration_days: 3,
    days: [
      { day_no: 1, title: "Arrival and the hidden lagoon by boat", places: ["Invented Lagoon Town"], overnight_place: "Invented Lagoon Town", needs: [need("hotel", "suggested"), need("guide", "covered"), need("transfer", "unmatched")] },
      { day_no: 2, title: "Valley jeep day with lunch at a farm", places: ["Invented Valley"], overnight_place: "Invented Valley", needs: [need("hotel", "suggested"), need("meal", "suggested"), need("activity", "suggested")] },
      { day_no: 3, title: "Departure", places: [], overnight_place: null, needs: [need("transfer", "unmatched")] },
    ],
    unmatched: [
      { day_no: 1, kind: "transfer", keywords: ["transfer"], place: "Invented Lagoon Town", why: "no active transfer service matches (transfer)" },
      { day_no: 3, kind: "transfer", keywords: ["transfer"], place: null, why: "no active transfer service matches (transfer)" },
    ],
    counts: { suggested: 4, covered: 1, unmatched: 2 },
    degraded: [],
  };
}
// AA-1258: the can-operate check of a 15-day tour with no hotel on 12 nights in a row, one marked night, a supplier
// not active and a warning, so the drawer shows the nights as one range line (invented data).
function operability(key: string): Operability {
  const night = (n: number) => ({ rule: "N1" as const, level: "block" as const, key: `N1:night:${n}`, detail: `night ${n} has no hotel`, overridable: true, covered: false });
  return {
    source_id: key,
    trip_plan_id: "tp-0001",
    status: "blocked",
    findings: [
      ...range(12).map((i) => night(i + 1)),
      { rule: "N3", level: "block", key: "N3:supplier:SUP-000045", detail: "supplier SUP-000045 is not active", overridable: true, covered: false },
      { rule: "N4", level: "warn", key: "N4:day:13", detail: "day 13: the hotel moves with no transfer", overridable: false, covered: false },
    ],
    findings_total: 14,
    exception_until: null,
    days: 15,
    no_hotel_nights: [14],
    no_hotel_nights_reason: "Invented night train between two invented towns",
    exception: null,
    overridable: { N1: range(12).map((i) => `N1:night:${i + 1}`), N3: ["N3:supplier:SUP-000045"] },
    not_overridable: "A missing rate or an inactive item cannot be overridden.",
    exception_default_days: 30,
    exception_max_days: 90,
  };
}

// AA-1259: what "Choose existing" finds (GET /booking/supply/options): room types and services (invented data).
const SUPPLY_OPTIONS: SupplyOption[] = [
  { kind: "room_type", id: "rt-0001", code: "HTL-000101", label: "Invented Lagoon Lodge · Double or twin", supplier_name: "Invented Lagoon Hospitality", destination_id: null, country_code: "VN", unit: "room_night" },
  { kind: "service", id: "svc-0001", code: "SVC-000201", label: "Invented lagoon pier transfer", supplier_name: "Invented Lagoon Transport", destination_id: null, country_code: "VN", unit: "vehicle" },
  { kind: "service", id: "svc-0002", code: "SVC-000202", label: "Invented valley transfer by jeep", supplier_name: "Invented Lagoon Transport", destination_id: null, country_code: "VN", unit: "vehicle" },
];

const WORKBENCH: Workbench = {
  ...READINESS,
  summary: {
    ...READINESS.summary,
    by_next_step: { not_served: 0, add_components: 731, fix_inactive: 4, load_rates: 96, approve_fx: 8, approve_rule: 0, recompute: 2, make_sellable: 30, done: 21 },
    by_missing: { components: 731, rates: 827, fx: 8, rule: 0, price: 839, sellable: 860, departures: 870, inclusions: 12 },
    provisional: 240,
  },
  items: WORKBENCH_ITEMS,
};

// AA-1091 (bk-054 / bk-055): a tour's price versions, the season calendars and the holiday events (invented data).
function priceVersion(no: number, status: PriceVersion["status"], from: string, to: string, by: Person = person("u-002", 1)): PriceVersion {
  return {
    id: `pv-${no}`,
    trip_plan_id: "tp-1",
    source_id: "tour-1",
    version_no: no,
    label: `2027 prices v${no}`,
    tariff_year: 2027,
    travel_from: from,
    travel_to: to,
    sale_from: null,
    sale_to: null,
    status,
    source: "staff",
    reason: status === "draft" ? null : "New ground operator rates for the dry season, with a longer pax band for families",
    replaces_id: null,
    created_by: by,
    created_at: "2026-11-02T08:00:00Z",
    submitted_at: status === "draft" ? null : "2026-11-02T09:00:00Z",
    approved_by: status === "published" || status === "superseded" ? person("u-003", 2) : null,
    approved_at: status === "published" || status === "superseded" ? "2026-11-03T09:00:00Z" : null,
    rejected_by: null,
    reject_reason: null,
    withdrawn_by: null,
    withdraw_reason: null,
    diff_sha256: status === "draft" ? null : "a".repeat(64),
    row_count: 6,
  };
}
const PRICE_VERSIONS: VersionList = {
  source_id: "tour-1",
  items: [
    // AA-1241 (S310): a pending version whose travel dates have all passed (the band offers Reject only) and the
    // viewer's own draft (a draft band row above the editor; Submit opens the propose drawer).
    priceVersion(5, "pending", "2026-06-01", "2026-09-30"),
    priceVersion(4, "draft", "2027-11-01", "2028-03-31", { id: STAFF_ME.cis_user_id, name: STAFF_ME.name }),
    priceVersion(3, "pending", "2027-04-01", "2027-10-31"),
    priceVersion(2, "published", "2026-11-01", "2027-10-31"),
    priceVersion(1, "superseded", "2026-01-01", "2026-10-31", { id: "migration:bk-054", name: null }),
  ],
  in_force: [{ version_id: "pv-2", version_no: 2, from: "2026-11-01", to: "2027-10-31" }],
  calendar: { id: "cal-1", name: "Invented bay", default_season: "low" },
};
// AA-1241 (S310): one version opened in the drawer: two of the matrix rows, the diff frozen at submit (none on a draft)
// and what it touches; the withdraw preview of a published version.
function versionDetail(v: PriceVersion): VersionDetail {
  const frozen = v.status !== "draft";
  // A draft's rows lie inside its travel dates: the editor refuses to propose a row outside them (S314).
  const items = PRICE_MATRIX.items
    .slice(0, 2)
    .map((r, i) => (frozen ? r : { ...r, pax_min: i ? 3 : 2, pax_max: i ? null : 2, valid_from: v.travel_from, valid_to: v.travel_to }));
  return {
    ...v,
    items,
    diff: frozen
      ? {
          rows: items.map((r, i) => ({
            position: r.position, channel: r.channel, currency: r.currency, pax_min: r.pax_min, pax_max: r.pax_max, season: r.season,
            valid_from: r.valid_from, valid_to: r.valid_to, old_amount: i ? "10450.00" : null, new_amount: r.amount,
            change_pct: i ? "4.78" : null, kind: i ? "changed" : "added", highlight: false, below_floor: false,
          })),
          removed: [],
          summary: { added: 1, changed: 1, unchanged: 0, removed: 0, up: 1, down: 0, highlighted: 0 },
          highlight_pct: "10",
        }
      : null,
    impact: frozen ? { open_quotes: 2, departures: 1, departure_dates: ["2027-05-02"], b2b_rows_changed: 1, rows_removed: 0 } : null,
  };
}
const WITHDRAW_PREVIEW = {
  priced_by: [{ version_id: "pv-1", version_no: 1, from: "2026-11-01", to: "2026-12-31" }],
  unquotable: [{ from: "2027-01-01", to: "2027-10-31" }],
};
const PLAN_CALENDAR: PlanCalendar = {
  source_id: "tour-1",
  season_calendar_id: "cal-1",
  season_calendar_name: "Invented bay",
  request: {
    season_calendar_id: "cal-2",
    season_calendar_name: "Invented place 2",
    requested_by: person("u-002", 1),
    requested_at: NOW,
    reason: "The tour spends most nights in the second place, so its seasons fit better",
  },
};
function seasonCalendar(i: number): SeasonCalendar {
  return {
    id: `cal-${i}`,
    owner_kind: i % 4 === 3 ? "supplier_contract" : "destination",
    destination_id: i % 4 === 3 ? null : `d-${i}`,
    supplier_contract_id: i % 4 === 3 ? `k-${i}` : null,
    name: i % 4 === 3 ? `Contract ${i} with a rather long supplier name for the wrap check` : `Invented place ${i}`,
    default_season: "low",
    pending_default_season: i === 2 ? "high" : null,
    default_requested_by: i === 2 ? person("u-002", 1) : null,
    default_request_reason: i === 2 ? "Most of the year is busy here since the new airport opened" : null,
    created_by: { id: "system:bk_trip_plan_sync", name: null },
    ranges: i % 3,
    waiting: i % 2,
    plans: i * 3,
  };
}
/** AA-1320: one year of every calendar that says something: each kind of range, one day at the year's edge, a missing
 *  holiday event, a country the catalog names without a code, a contract and an unknown place. */
function seasonTimeline(year: number): { year: number; items: SeasonTimelineItem[] } {
  const span = (from: string, to: string) => ({ from: `${year}-${from}`, to: `${year}-${to}` });
  const row = (i: number, more: Partial<SeasonTimelineItem>): SeasonTimelineItem => ({
    calendar_id: `cal-${i}`, name: `Invented place ${i}`, owner_kind: "destination", country_iso2: "VN", country_name: "Vietnam", plans: i * 3,
    segments: [{ ...span("01-01", "12-31"), season: "low" }], stop_sales: [], festive: [], missing_events: [], ...more,
  });
  return {
    year,
    items: [
      row(1, {
        segments: [
          { ...span("01-01", "02-05"), season: "low" }, { ...span("02-06", "02-20"), season: "festive" }, { ...span("02-21", "03-31"), season: "peak" },
          { ...span("04-01", "05-31"), season: "low" }, { ...span("06-01", "08-31"), season: "high" }, { ...span("09-01", "12-30"), season: "low" },
          { ...span("12-31", "12-31"), season: "peak" },
        ],
        festive: [{ ...span("02-06", "02-20"), country: "VN", code: "invented_festival_0", name: "Invented festival of lanterns 0" }],
        stop_sales: [span("01-01", "01-01"), span("07-10", "07-20"), span("07-15", "07-25")],
      }),
      row(2, { missing_events: [{ country: "VN", code: "invented_festival_4" }, { country: "VN", code: "invented_festival_8" }] }),
      row(4, { country_iso2: null, country_name: "Invented isles", segments: [{ ...span("01-01", "12-31"), season: "high" }] }),
      row(5, { country_iso2: null, country_name: null, segments: [{ ...span("01-01", "11-30"), season: "low" }, { ...span("12-01", "12-31"), season: "peak" }] }),
      row(7, { owner_kind: "supplier_contract", country_iso2: null, country_name: null, name: "Contract 7 with a rather long supplier name for the wrap check", stop_sales: [span("05-01", "05-03")] }),
    ],
  };
}
const SEASON_CALENDARS = { items: range(ROWS).map(seasonCalendar), season_codes: ["low", "high", "peak", "festive"] as SeasonCode[] };
function holidayEvent(i: number): HolidayEvent {
  const state = (["approved", "pending", "ending", "rejected"] as const)[i % 4];
  return {
    id: `he-${i}`,
    country_iso2: ["VN", "TH", "KH", "LA"][i % 4],
    code: `invented_festival_${i}`,
    name: `Invented festival of lanterns ${i}`,
    year: 2027,
    date_from: "2027-02-0" + ((i % 8) + 1),
    date_to: "2027-02-1" + (i % 8),
    status: state === "ending" ? "approved" : state,
    state,
    reason: "Dates from the invented national holiday calendar published for the year",
    created_by: person("u-002", 1),
    decided_by: state === "pending" ? null : person("u-003", 2),
    reject_reason: state === "rejected" ? "Wrong year" : null,
    withdraw_reason: null,
    end_requested_by: state === "ending" ? person("u-004", 3) : null,
    end_reason: state === "ending" ? "Entered twice for the same year" : null,
    ended_by: null,
    calendars: i % 3,
  };
}
const HOLIDAY_EVENTS = {
  items: range(ROWS).map(holidayEvent),
  countries: [
    { iso2: "KH", name: "Cambodia" },
    { iso2: "LA", name: "Laos" },
    { iso2: "TH", name: "Thailand" },
    { iso2: "VN", name: "Vietnam" },
  ],
};
const RATE_CARDS: Listed<RateCardRow> = {
  today: "2026-10-23",
  items: (
    [
      ["pending", null, "0.0500"],
      ["in_force", "e1000000-0000-4000-8000-000000000101", "0.0800"],
      ["in_force", null, "0.0450"],
      ["expired", null, "0.0400"],
      ["scheduled", "e1000000-0000-4000-8000-000000000101", null],
    ] as const
  ).map(([status, source, discount], i) => ({
    id: `rc-${i}`,
    status,
    created_by: person("u-002", 1),
    created_at: NOW,
    approved_by: status === "pending" ? null : person("u-003", 2),
    approved_at: status === "pending" ? null : NOW,
    can_approve: status === "pending",
    partner_id: "pt-2",
    agency_name: "Blue Bamboo Holidays 3",
    trip_plan_id: source ? "tp-1" : null,
    source_id: source,
    discount_pct: discount,
    ends_contract_rate: discount === null,
    valid_from: "2026-10-01",
    valid_to: status === "expired" ? "2026-09-30" : "2027-09-30",
    contract_ref: "Invented contract BB-2026-07",
    note: null,
  })),
};

// ── CIS photos (AA-1480) ─────────────────────────────────────────────────────
// The API sends the finished URL of each size next to the photo's path. These name the photos CDN, the host CIS hands
// out once its photo host setting is on the CDN, with the width of the size in the file name.
const PHOTO_CDN = "https://img.lumiguides.it.com/testland";
const photoFile = (name: string, width: number) => `${PHOTO_CDN}/${name}-${width}.webp?v=0a1b2c3d4e5f`;
const photoUrls = (name: string) => ({ url_large: photoFile(name, 1600), url_medium: photoFile(name, 960), url_small: photoFile(name, 600) });
const coverUrls = (name: string | null) => ({
  cover_url_large: name && photoFile(name, 1600),
  cover_url_medium: name && photoFile(name, 960),
  cover_url_small: name && photoFile(name, 600),
});

// ── Catalog trip plans ───────────────────────────────────────────────────────
function tripPlan(i: number): TripPlanListItem {
  return {
    source_system: "cis",
    source_id: `tour-${pad(i + 1, 5)}`,
    tour_id: `tour-${pad(i + 1, 5)}`,
    sku: `AA-VN-${pad(i + 1, 4)}-PRIVATE`,
    title: `Grand Indochina Discovery: Hanoi, Ha Long Bay, Hoi An, Angkor and the Mekong Delta ${i}`,
    country: (["Vietnam", "Cambodia", "Laos", "Thailand"] as const)[i % 4],
    duration_days: 14 + (i % 8),
    cover_photo_path: `/content/photos/layout-tour-${i}`,
    ...coverUrls(`layout-tour-${i}`),
    photo_count: 24,
    lifecycle_stage: "published",
    updated_at: NOW,
    plan_id: i % 3 ? uuid("6", i) : null,
    has_commercial_row: i % 3 !== 0,
    sellable: i % 2 === 0,
    trip_style: "Private family adventure with soft trekking",
    default_channel: i % 2 ? "b2b" : "b2c_tailor_made",
    price_hint: { amount: "4850.00", currency: "USD", basis: "per_person" },
    // AA-996 slice 2: the widest real values (a 5-digit price with season, a long supplier, eight long places).
    from_price: i % 2 === 0 ? { amount: "12485.00", currency: "USD", basis: "per_person", season: "Low season" } : null,
    supplier_id: i % 3 ? uuid("5", i) : null,
    supplier: i % 3 ? { id: uuid("5", i), code: `SUP-${pad(i + 1)}`, company_name: "Red River Destination Management Company", status: "active" } : null,
    destinations: ["Hanoi", "Ha Long Bay", "Hoi An Ancient Town", "Siem Reap", "Phnom Penh", "Can Tho", "Luang Prabang", "Vientiane"].slice(0, 2 + (i % 7)),
  };
}

// AA-996 slice 2: one trip plan with its CIS content (long text) and the price matrix (priced and hand rows).
// AA-1455: the tour page's "DMCs & hotels" tab. CHOICES_PLAN has a pending operating DMC (N3 blocks selling), two DMCs
// with a ready package (the second hidden under "one"), one agency override, and two AA hotel nights: night 1 prices,
// night 15 is past the 15-day tour's last night (flagged off the itinerary before the tour sync drops it).
export const CHOICES_PLAN = "tour-01455";
const DMC_A = uuid("d", 1455);
const DMC_B = uuid("d", 1456);
function tourDmcs(sourceId: string): TourDmcs {
  return {
    source_id: sourceId, trip_plan_id: uuid("p", 1455), dmc_display: "one", priced_by_package: true, chosen_supplier_id: DMC_A,
    dmcs: [
      { supplier_id: DMC_A, supplier_code: "SUP-001455", name: "Invented Lotus Valley Destination Management Company", service_id: uuid("s", 1455), chosen: true },
      { supplier_id: DMC_B, supplier_code: "SUP-001456", name: "Invented Paper Kite Journeys", service_id: uuid("s", 1456), chosen: false },
    ],
    overrides: [{ id: uuid("e", 1455), partner_id: "pt-1", trip_plan_id: uuid("p", 1455), source_id: sourceId, dmc_display: "one", supplier_id: DMC_B,
      supplier_name: "Invented Paper Kite Journeys", note: null, updated_by: "u-001", updated_at: NOW }],
  };
}
function tourHotels(sourceId: string): TourHotels {
  const night = (n: number, off: string | null) => ({
    night_no: n, hotel_id: uuid("f", n), hotel_code: `HTL-00${1450 + n}`, hotel_name: "Invented Moonwell Garden Hotel", star_rating: 4,
    room_type_id: uuid("f", 100 + n), room_type: "Deluxe Double",
    replaces: { hotel_id: uuid("r", 1), hotel_code: "HTL-003101", hotel_name: "Invented Lagoon Riverside Boutique Retreat", star_rating: 4, room_type_id: uuid("r", 1) },
    prices: off === null, reason: off === null ? null : "hotel_part_not_separate", off_itinerary: off, note: null, assigned_by: "u-001", updated_at: NOW,
  });
  return {
    source_id: sourceId, trip_plan_id: uuid("p", 1455), hotel_display: "both", priced_by_package: false, itinerary_checked: true,
    nights: [night(1, null), night(15, "night_after_the_last_day")],
    overrides: [{ id: uuid("e", 1456), partner_id: "pt-2", trip_plan_id: uuid("p", 1455), source_id: sourceId, hotel_display: "dmc", note: null, updated_by: "u-001", updated_at: NOW }],
  };
}
const DMC_SUGGESTIONS: DmcSuggestions = { view_ready: true, items: [] };

function tripPlanDetail(sourceId: string): TripPlanDetail {
  return {
    ...tripPlan(1),
    source_id: sourceId,
    source_version: 4,
    slug: "grand-indochina-discovery",
    subtitle: "Fourteen days from the Red River Delta to the temples of Angkor",
    summary: "A long private journey through Vietnam and Cambodia with soft trekking, home stays and boat days. ".repeat(4),
    description: null,
    highlights: ["Ha Long Bay overnight cruise", "Angkor Wat at sunrise"],
    duration_raw: "15 days / 14 nights",
    inclusions: "All private transfers and the internal flights\nEnglish-speaking guides every day\nBreakfast daily, 9 lunches, 4 dinners",
    exclusions: "International flights\nVisa fees\nTravel insurance and personal expenses",
    best_time_to_go: "October to April",
    group_size: "2-12",
    itinerary_text: null,
    published_at: NOW,
    content_hash: "h",
    commercial_notes: "DMC net rates 2027, 2 pax minimum, child policy as per contract",
    days: range(15).map((d) => ({ day_number: d + 1, title: `Day ${d + 1} title`, body: "Body", places: ["Hanoi"] })),
    photos: range(3).map((i) => ({
      photo_id: uuid("f", i), path: `/content/photos/layout-plan-${i}`, ...photoUrls(`layout-plan-${i}`), place_label: PLACE_NAMES[i], position: i + 1,
    })),
    cases_started: 3,
    commercial: { created_at: EARLIER, updated_at: NOW, created_by: { id: "u-001", name: PERSON_NAMES[1] }, updated_by: null },
  };
}

const PRICE_MATRIX: PriceMatrix = {
  source_id: "",
  // AA-1029: the from price is the suggested retail price of the cheapest b2b row for 2 (root ADR 0019 b15).
  from_price: { amount: "15610.00", currency: "USD", basis: "per_person", season: "Low season" },
  items: [
    { position: 1, channel: "b2b", season: "Low season", peak: false, valid_from: "2027-01-01", valid_to: "2027-04-30", pax_min: 2, pax_max: 2, currency: "USD", amount: "12485.00", net_amount: "8365.00", net_currency: "USD", effective_margin: "0.3000", priced_on: "2026-10-20", priced: true, overridden: false, computed: true, rrp_amount: "15610.00" },
    { position: 2, channel: "b2b", season: "Low season", peak: false, valid_from: "2027-01-01", valid_to: "2027-04-30", pax_min: 3, pax_max: 4, currency: "USD", amount: "10950.00", net_amount: null, net_currency: null, effective_margin: null, priced_on: null, priced: false, overridden: false, computed: false, rrp_amount: "13690.00" },
    { position: 3, channel: "fixed_departure", season: "Tet holiday peak", peak: true, valid_from: "2027-02-01", valid_to: "2027-02-20", pax_min: 11, pax_max: null, currency: "EUR", amount: "11250.00", net_amount: "185000000.00", net_currency: "VND", effective_margin: "0.1890", priced_on: "2026-10-20", priced: true, overridden: true, computed: true, rrp_amount: null },
  ],
  reference: { raw: "from USD 12,900 per person", amount: "12900.00", currency: "USD", reviewed_by: null, reviewed_at: null },
  changes: [
    { at: "2026-10-20T08:00:00Z", change_source: "cost_sheet", changed_by: "system:bk_price_recompute", rows: 3 },
    { at: "2026-10-18T08:00:00Z", change_source: "staff", changed_by: "u-001", rows: 2 },
  ],
};

const TRIP_PLAN_FACETS: TripPlanFacets = {
  total: 412,
  sellable: 276,
  orphaned: 9,
  countries: [
    { country: "Vietnam", tours: 188, sellable: 131 },
    { country: "Cambodia", tours: 74, sellable: 49 },
    { country: "Laos", tours: 61, sellable: 38 },
    { country: "Thailand", tours: 89, sellable: 58 },
  ],
  trip_styles: ["Private family adventure with soft trekking", "Classic culture and food", "Beach and islands"],
  stages: { ready_to_sell: 18, needs_prices: 96 }, // AA-1327
};

function orphanedPlan(i: number): OrphanedPlanItem {
  return {
    source_system: "cis",
    source_id: `tour-${pad(900 + i, 5)}`,
    plan_id: uuid("7", i),
    orphaned: true,
    sellable: i % 2 === 0,
    trip_style: "Private family adventure with soft trekking",
    default_channel: "b2c_tailor_made",
    price_hint: { amount: "4850.00", currency: "USD", basis: "per_person" },
    updated_at: NOW,
    catalog: {
      source_system: "cis",
      source_id: `tour-${pad(900 + i, 5)}`,
      state: i % 3 ? "retired" : "paused",
      reason: "Supplier closed the river route for the whole 2027 season after the new dam works were announced",
      changed_at: NOW,
    },
    open_cases: 3,
    future_departures: 2,
    confirmed_holds: 1,
  };
}

// ── B2B desk (AA-975) ────────────────────────────────────────────────────────
const SLAS: OnRequestLine["sla"][] = ["overdue", "due_soon", "on_time", "answered", "closed"];
function onRequestLine(i: number): OnRequestLine {
  const sla = SLAS[i % SLAS.length];
  const answered = sla === "answered" || sla === "closed";
  return {
    hold_id: uuid("8", i),
    line_ref: `L${i + 1}`,
    status: answered ? (i % 2 ? "confirmed" : "declined") : "on_request",
    sla,
    answer_due_at: NOW,
    requested_at: EARLIER,
    answered_at: answered ? NOW : null,
    answered_by: answered ? person("u-002", 1) : null,
    decline_code: answered && i % 2 === 0 ? "supplier_unavailable" : null,
    trip_case: { id: uuid("c", i), code: `TC-${pad(i + 1)}` },
    proposal_ref: `PRP-${pad(i + 1)}-V2`,
    partner: { id: uuid("9", i), agency_name: `Southeast Asia Discovery Travel and Incentives Agency Ltd ${i}`, tenant_id: "agency-tenant-with-a-long-identifier-0001" },
    component: {
      id: uuid("a", i),
      kind: i % 2 ? "hotel_room" : "service",
      label: i % 2 ? "Family Suite with River View and Private Balcony" : "Private Hoi An Ancient Town Walking Tour with Lantern Making Workshop",
      supplier: { id: SUP_ID, name: "Vietnam Heritage Riverside Hospitality and Transport Joint Stock Company" },
    },
    service_date: "2027-01-14",
    nights: i % 2 ? 3 : null,
    pax: { adult: 4, child: 2, infant: 1 },
    seats: 7,
    departure: i % 3 ? { id: uuid("b", i), start_date: "2027-01-10" } : null,
  };
}
const DESK_SUMMARY: DeskSummary = {
  on_request: { open: 23, overdue: 4, due_soon: 6 }, open_incidents: 2, departures_at_risk: 3, due_soon_hours: 24,
  supplier_requests: { open: 12, overdue: 5, answered: 9, all: 21 }, supplier_gate: { waiting: 7 },
  agency_bookings: { awaiting_approval: 2 }, include_test: false,
};
// AA-1322: the desk inbox, one row of every action (worst case: long agency, item and supplier names, a late deadline,
// a passed service date, a price change with both totals).
const INBOX_ACTIONS: [InboxItem["kind"], InboxItem["action"]][] = [
  ["quote_requested", "chase_supplier"], ["quote_requested", "ask_suppliers"], ["supplier_answered", "offer_alternative"],
  ["supplier_answered", "ask_again"], ["price_changed", "follow_up_price"], ["agency_confirmed", "answer_line"],
  ["agency_confirmed", "answer_on_suppliers_tab"], ["agency_confirmed", "send_supplier_booking"],
  ["agency_confirmed", "issue_invoice"], ["payment_received", "approve_payment"], ["hold_ends_soon", "chase_suppliers_hold"],
  ["hold_ends_soon", "remind_agency"],
];
function inboxItem(i: number): InboxItem {
  const [kind, action] = INBOX_ACTIONS[i % INBOX_ACTIONS.length];
  const confirmed = kind === "agency_confirmed" || kind === "payment_received";
  const money = action === "follow_up_price" || action === "issue_invoice" || action === "approve_payment";
  return {
    key: `${action}:${i}`, kind, action,
    waiting_since: `2026-09-${pad(27 - (i % 20), 2)}T0${i % 9}:15:00+00:00`,
    due_at: kind === "payment_received" || action === "issue_invoice" ? null : `2026-09-${pad(26 + (i % 4), 2)}T10:00:00+00:00`,
    agency_name: `Lanternfield Travel & Expeditions Partnership Company ${i + 1}`,
    case_code: confirmed ? `TC-${pad(40 + i, 6)}` : null,
    proposal_ref: confirmed ? null : `crm-proposal:${uuid("e", i)}`,
    title: "Grand Indochina Discovery: Hanoi, Ha Long Bay, Hoi An, Angkor and the Mekong Delta",
    detail: action === "issue_invoice" ? "deposit" : "Lotus Garden Hotels & Resorts Destination Management Company",
    service_date: "2026-10-05", service_date_passed: i === 5,
    hold_id: uuid("h", i), line_ref: confirmed ? "room" : null, request_code: `SR-${pad(100 + i, 6)}`,
    supplier_booking: action === "send_supplier_booking" ? `SB-${pad(i, 6)}` : null,
    invoice_id: money ? uuid("f", i) : null, invoice_number: action === "approve_payment" ? "AAT-2026-000004" : null,
    amount: money ? { currency: "USD", value: "12480.00", before: action === "follow_up_price" ? "11950.00" : null } : null,
    // A hold with no line waiting for a supplier is on no desk tab (its drawer says so); a price change whose hold
    // also ends soon is one row with both pills.
    on_gate: !confirmed && action !== "remind_agency",
    hold_ends_soon: kind === "hold_ends_soon" || action === "follow_up_price",
  };
}
const DESK_INBOX: DeskInbox = {
  items: range(ROWS).map(inboxItem),
  counts: { quote_requested: 5, supplier_answered: 4, price_changed: 2, agency_confirmed: 8, payment_received: 2, hold_ends_soon: 4 },
  total: 25, truncated: true, unavailable: [], billing: true, hold_ends_soon_hours: 24, time_zone: "Asia/Ho_Chi_Minh",
};
// AA-1075: a departure manifest (counts only) and staff-entered agency bookings.
function manifest(id: string) {
  return {
    departure: { id, start_date: "2027-01-10", status: "guaranteed", capacity: 24, min_to_operate: 12, source_id: "tour-00001",
                 title: "Grand Indochina Discovery: Hanoi, Ha Long Bay, Hoi An, Angkor and the Mekong Delta" },
    generated_at: NOW,
    totals: { adult: 14, child: 3, infant: 1, seats: 17, bookings: 5 },
    rooms: [{ occupancy: "double", count: 7 }, { occupancy: "single", count: 2 }],
    bookings: range(5).map((i) => ({
      trip_case_id: uuid("c", i), trip_case_code: `TC-${pad(i + 1, 6)}`, agency: `Lanternfield Travel ${i + 1}`,
      agency_ref: `AG-${2040 + i}`, entered_via: i % 2 ? "staff" : "api", line_ref: "tour",
      line_status: i === 4 ? "on_request" : "confirmed", travellers: { adult: 3, child: i % 2, infant: i === 0 ? 1 : 0 },
      rooms: [{ occupancy: "double", count: 1 }, { occupancy: "single", count: 1 }],
    })),
    supplier_bookings: range(3).map((i) => ({
      code: `SB-${pad(i + 1, 6)}`, trip_case_code: i ? `TC-${pad(i, 6)}` : null, service: "Airport transfer, private van",
      supplier: "Ferncliff Coaches", service_date: "2027-01-10", service_time: "07:45", pickup_point: "Lobby, Willowmere Hotel",
      status: "confirmed", confirmation_ref: `FC-${100 + i}`,
    })),
  };
}

function deskEntry(i: number) {
  const waiting = i < 2;
  return {
    id: uuid("e", i), status: waiting ? "awaiting_approval" : i % 5 === 4 ? "rejected" : "booked",
    agency: { partner_id: uuid("a", i), name: `Lanternfield Travel ${i + 1}`, tenant_id: uuid("t", i) },
    agency_ref: `AG-MAIL-${100 + i}`, quote_id: uuid("q", i), hold_id: uuid("h", i), hold_expires_at: NOW,
    trip_case: waiting ? null : { id: uuid("c", i), code: `TC-${pad(i + 1, 6)}` }, currency: "USD",
    total: waiting ? "1180.00" : "1450.00", quoted_total: "1450.00", floor_total: "1300.00",
    override_total: waiting ? "1180.00" : null, override_reason: waiting ? "Repeat group, matched an offer" : null,
    entered_by: person("u-002", 1), entered_at: NOW, decided_by: null, decided_at: null, can_decide: waiting,
  };
}

function deskDepartures(): DeskDepartures {
  return {
    from: "2026-10-24",
    to: "2027-04-24",
    items: range(ROWS).map((i) => ({
      id: uuid("b", i),
      trip_plan_id: uuid("6", i),
      source_id: `tour-${pad(i + 1, 5)}`,
      tour_title: `Grand Indochina Discovery: Hanoi, Ha Long Bay, Hoi An, Angkor and the Mekong Delta ${i}`,
      start_date: "2027-01-10",
      capacity: 24,
      held: 6,
      sold: 12,
      available: 6,
      status: (["scheduled", "guaranteed", "cancelled"] as const)[i % 3],
      auto_confirm: i % 2 === 0,
      partners: 5,
      // AA-1073: a minimum on every other departure, one at risk in four, allotments on some.
      min_to_operate: i % 2 ? 16 : 0,
      decision_date: "2026-12-20",
      at_risk: i % 3 === 0 && i % 2 === 1, // scheduled, with a minimum
      allotted: i % 3 === 0 ? 8 : 0,
      allotment_unused: i % 3 === 0 ? 5 : 0,
      open_incident:
        i % 4 === 0
          ? { id: `inc-${i}`, departure_id: uuid("b", i), incident_code: "political", flagged_at: NOW, flagged_by: person("u-002", 1), cleared_at: null, cleared_by: null }
          : null,
    })),
  };
}

// ── AA-1073: the Departures tab of a trip plan and the allotments of one departure ────────────────────────────────
const AGENCIES_1073 = ["Southeast Asia Discovery Travel and Incentives Agency Ltd", "Lanternfield Travel", "Copperbay Trips"];

function planDeparture(i: number): Departure {
  const day = `2027-0${1 + (i % 6)}-${String(10 + (i % 18)).padStart(2, "0")}`;
  return {
    id: uuid("b", i), trip_plan_id: uuid("6", 2), start_date: day, capacity: 24, held: 3, sold: 9 + (i % 5),
    available: 4, allotted: i % 3 === 0 ? 8 : 0, allotment_unused: i % 3 === 0 ? 5 : 0,
    status: (["scheduled", "guaranteed", "cancelled", "scheduled"] as const)[i % 4], auto_confirm: i % 2 === 0,
    min_to_operate: i % 2 ? 16 : 0, seats_to_guarantee: i % 2 ? 4 : null, sales_cutoff_days: 7, decision_days_before: 21,
    sales_close_date: day, decision_date: "2026-12-20", at_risk_at: i % 4 === 3 ? NOW : null, at_risk: i % 4 === 3,
    created_at: EARLIER, updated_at: NOW,
  };  // prettier-ignore
}

function planDepartures(sourceId: string): DepartureList {
  return {
    trip_plan_id: uuid("6", 2), source_id: sourceId, items: range(12).map(planDeparture), defaults: { decision_days_before: 21 },
  };
}

function allotment(i: number, departureId: string): Allotment {
  const state = (["in_force", "pending", "released", "ended"] as const)[i % 4];
  return {
    id: `ab000000-0000-4000-8000-${pad(i, 12)}`, departure_id: departureId,
    partner: { id: uuid("9", i), agency_name: AGENCIES_1073[i % 3]! }, seats: 4 + i, release_days_before: 14,
    release_date: "2026-12-27", state, replaces_id: null, created_by: person("u-002", 1), created_at: EARLIER,
    approved_by: state === "pending" ? null : person("u-001", 0), approved_at: state === "pending" ? null : NOW,
    released_at: state === "released" ? NOW : null, ended_by: state === "ended" ? person("u-001", 0) : null,
    ended_at: state === "ended" ? NOW : null, end_reason: state === "ended" ? "withdrawn" : null,
    used: state === "in_force" ? 2 : null, unused: state === "in_force" ? 2 + i : null,
  };  // prettier-ignore
}

function departureAllotments(departureId: string): AllotmentList {
  const departure = { ...planDeparture(0), id: departureId };
  return {
    departure,
    items: range(4).map((i) => allotment(i, departureId)),
    partner_options: AGENCIES_1073.map((name, i) => ({ id: uuid("9", i), agency_name: name })),
  };
}

// ── AA-1073 rest (bk-048): the departure board, its drawer (agencies, ops, fees, price) ──────────────────────────
const BOARD_TOURS = [
  "Grand Indochina Discovery: Hanoi, Ha Long Bay, Hoi An, Angkor and the Mekong Delta",
  "Invented Lantern Valley Trek",
  "Copper Coast Cycling Week",
];

function boardDeparture(i: number, month: string): BoardDeparture {
  const day = `${month}-${String(1 + ((i * 3) % 28)).padStart(2, "0")}`;
  const status = (["scheduled", "guaranteed", "cancelled", "scheduled"] as const)[i % 4];
  return {
    id: uuid("c", i), trip_plan_id: uuid("6", i % 3), source_id: `tour-${pad((i % 3) + 1, 5)}`,
    tour_title: BOARD_TOURS[i % 3]!, country: ["Vietnam", "Laos", "Cambodia"][i % 3]!, start_date: day, status,
    capacity: 24, held: 3, sold: status === "cancelled" ? 0 : 6 + (i % 9), allotted: i % 3 === 0 ? 8 : 0,
    allotment_unused: i % 3 === 0 ? 5 : 0, free: status === "cancelled" ? 0 : 7, occupancy_pct: `${(37.5 + (i % 5) * 10).toFixed(1)}`,
    min_to_operate: i % 2 ? 16 : 0, at_risk: i % 4 === 3, open_incident: i % 5 === 0 ? { id: `inc-${i}`, incident_code: "road" } : null,
    agencies_count: 1 + (i % 4), auto_confirm: i % 2 === 0, meeting_point: i % 2 ? "Old Quarter lantern gate, Hang Bac street" : null,
    meeting_time: i % 2 ? "07:30:00" : null,
    price: {
      hint: { amount: "1249.00", currency: "USD", basis: "per_person" },
      adjustment: i % 3 === 1 ? { id: uuid("e", i), adjust_pct: "-0.1000", amount: null, currency: null } : null,
      early_booking: i % 4 === 0 ? { days: 60, pts: "0.0300", until: "2026-12-01" } : null,
    },
  };  // prettier-ignore
}

function boardPage(query: URLSearchParams): BoardPage {
  const month = (query.get("from") ?? "2026-10-01").slice(0, 7);
  let items = range(16).map((i) => boardDeparture(i, month));
  if (query.get("status")) items = items.filter((d) => d.status === query.get("status"));
  if (query.get("at_risk") === "true") items = items.filter((d) => d.at_risk);
  return {
    items, total: items.length, limit: 500, offset: 0, from: `${month}-01`, to: `${month}-28`,
    totals: { departures: items.length, capacity: 24 * items.length, held: 3 * items.length, sold: 140, free: 90, at_risk: 4, incidents: 4 },
    countries: ["Cambodia", "Laos", "Vietnam"],
    plans: BOARD_TOURS.map((title, i) => ({ source_id: `tour-${pad(i + 1, 5)}`, title })),
  };  // prettier-ignore
}

function boardDetail(id: string): BoardDetail {
  const departure = { ...boardDeparture(1, "2026-10"), id };
  return {
    departure,
    agencies: AGENCIES_1073.map((agency_name, i) => ({
      partner_id: uuid("9", i), agency_name, held: i, sold: 2 + i, cases: [{ id: uuid("1", i), code: `TC-${pad(4100 + i)}` }],
      allotment: i === 0 ? { id: uuid("a", i), seats: 8, state: "in_force", release_date: "2026-12-27", used: 2, unused: 6 } : null,
    })),  // prettier-ignore
    ops: {
      meeting_point: "Old Quarter lantern gate, Hang Bac street", meeting_time: "07:30:00", ops_note: "Coach two waits at gate B",
      staff: [
        { id: uuid("f", 0), role: "tour_leader", staff: person("u-002", 1), supplier: null, assigned_by: person("u-001", 0), assigned_at: EARLIER },
        { id: uuid("f", 1), role: "guide", staff: null, supplier: { id: uuid("5", 1), code: "SUP-000041", name: "Ridgeway Guides Company" }, assigned_by: person("u-001", 0), assigned_at: EARLIER },
      ],
      staff_options: [person("u-001", 0), person("u-002", 1)],
      supplier_options: [{ id: uuid("5", 1), code: "SUP-000041", name: "Ridgeway Guides Company" }],
    },  // prettier-ignore
    fees: [
      {
        id: uuid("d", 0), departure_id: id, start_date: departure.start_date, partner: { id: uuid("9", 0), agency_name: AGENCIES_1073[0]! },
        reason: "min_shortfall", seats: 4, price_per_seat: "25.50", currency: "USD", amount: "102.00", note: null, status: "pending",
        created_by: person("u-002", 1), created_at: EARLIER, decided_by: null, decided_at: null, billed: false, invoice_number: null,
        can_decide: true,
      },
      {
        id: uuid("d", 1), departure_id: id, start_date: departure.start_date, partner: { id: uuid("9", 1), agency_name: AGENCIES_1073[1]! },
        reason: "allotment_unreleased", seats: 2, price_per_seat: "40.00", currency: "USD", amount: "80.00", note: "Two seats kept past the release date",
        status: "approved", created_by: person("u-002", 1), created_at: EARLIER, decided_by: person("u-001", 0), decided_at: NOW, billed: true,
        invoice_number: "AAT-2026-000012", can_decide: false,
      },
    ],  // prettier-ignore
    fee_suggestions: [
      { reason: "min_shortfall", partner_id: null, seats: 5 },
      { reason: "allotment_unreleased", partner_id: uuid("9", 0), seats: 6 },
    ],
    price_adjustments: [
      {
        id: uuid("e", 1), departure_id: id, adjust_pct: "-0.1000", amount: null, currency: null, reason: "Low season push for the Hanoi group",
        state: "in_force", replaces_id: null, created_by: person("u-002", 1), created_at: EARLIER, approved_by: person("u-001", 0),
        approved_at: NOW, ended_by: null, ended_at: null, end_reason: null, can_approve: false,
      },
    ],  // prettier-ignore
    partner_options: AGENCIES_1073.map((agency_name, i) => ({ id: uuid("9", i), agency_name })),
  };
}

// ── AA-996: Catalog → Destinations / Countries (long names, every optional field filled) ─────────────────────────
const PLACE_NAMES = ["Ha Long Bay (Lan Ha Bay and Cat Ba Archipelago)", "Luang Prabang", "Siem Reap", "Chiang Mai Old City"];
const GEO_COUNTRIES = ["Vietnam", "Laos", "Cambodia", "Thailand", "Myanmar", "Bhutan", "Nepal", "Indonesia"];
const GEO_ISO = ["VN", "LA", "KH", "TH", "MM", "BT", "NP", "ID"];

function destination(i: number): DestinationItem {
  const inactive = i % 6 === 5;
  return {
    destination_id: uuid("d", i),
    name: `${PLACE_NAMES[i % PLACE_NAMES.length]}${i > 3 ? ` ${i}` : ""}`,
    country: GEO_COUNTRIES[i % GEO_COUNTRIES.length],
    country_code: GEO_ISO[i % GEO_ISO.length],
    lat: -8.4095 + i * 1.111111,
    lng: 115.1889 - i * 0.733333,
    cover_photo_path: null,
    ...coverUrls(null),
    cover_image_url: null,
    photo_count: (i * 7) % 130,
    status: inactive ? "inactive" : "active",
    status_reason: inactive ? "No contracted guides for the 2026-27 season after the operator closed" : null,
    internal_notes: inactive ? "Check again with the DMC in March." : null,
    profile_updated_at: inactive ? NOW : null,
    profile_updated_by: inactive ? "u-001" : null,
    profile_updated_by_name: inactive ? "Alexandra Montgomery-Whitfield" : null,
    // AA-997: a few places CIS keeps off customer maps (the row's extra badge is the widest name cell)
    hidden_from_customers: i % 7 === 3 || i % 11 === 6,
    hidden_reason: i % 7 === 3 ? "location_unconfirmed" : i % 11 === 6 ? "merged" : null,
    merged_into: i % 7 !== 3 && i % 11 === 6 ? uuid("d", i + 1) : null,
  };
}

function destinationPage(): DestinationPage {
  return {
    ...page(range(ROWS).map(destination), 1872),
    summary: { total: 1872, active: 1790, inactive: 82, countries: 14, hidden: 57 },
  };
}

function destinationDetail(id: string): DestinationDetail {
  return { ...destination(5), destination_id: id, active_suppliers: 12, active_hotels: 34, active_services: 120, photos: [] };
}

function countryItem(i: number): CountryItem {
  return {
    country_code: GEO_ISO[i % GEO_ISO.length],
    name: GEO_COUNTRIES[i % GEO_COUNTRIES.length],
    destinations: 120 + i * 37,
    photos: i % 4 === 2 ? 0 : 1400 + i * 211,
    cover_photo_path: i % 4 === 2 ? null : `/content/photos/layout-country-${i}`,
    ...coverUrls(i % 4 === 2 ? null : `layout-country-${i}`),
    tours: 30 + i * 9,
    active_suppliers: 4 + i,
    area: i % 2 ? "Indochina and the Mekong region" : null,
    booking_reference: true,
    status: i === 3 ? "inactive" : "active",
    status_reason: i === 3 ? "Paused while the new DMC contract is signed" : null,
    internal_notes: null,
    profile_updated_at: i === 3 ? NOW : null,
    profile_updated_by: null,
    profile_updated_by_name: null,
  };
}

const COUNTRY_LIST: CountryList = {
  items: range(GEO_ISO.length).map(countryItem),
  total: GEO_ISO.length,
  areas: ["Indochina and the Mekong region"],
  unmapped: [{ name: "Tibet Autonomous Region", destinations: 3 }],
};

function countryDetail(iso: string): CountryDetail {
  return {
    ...countryItem(1),
    country_code: iso.toUpperCase(),
    destination_items: range(ROWS).map(destination),
    tour_items: range(12).map((i) => ({
      source_id: uuid("t", i),
      title: `Classic Mekong Discovery from Huay Xai to Luang Prabang by Slow Boat ${i}`,
      sku: `LA-${10 + i}D`,
      duration_days: 10 + i,
      cover_photo_path: null,
      ...coverUrls(null),
      sellable: i % 3 === 0,
    })),
    photo_items: range(24).map((i) => ({
      path: `/content/photos/layout-gallery-${i}`,
      ...photoUrls(`layout-gallery-${i}`),
      caption: i % 5 === 4 ? null : `${PLACE_NAMES[i % PLACE_NAMES.length]} ${i}`,
      destination_id: i % 3 === 2 ? null : uuid("d", i),
    })),
  };
}

// ── Router ───────────────────────────────────────────────────────────────────
const billingPage = <T,>(items: T[], total: number): BillingPage<T> => ({ items, total, limit: ROWS, offset: 0 });

// ── Supplier bills (AA-996 review fix: the list exports CSV like every list page) ─────────────────────────────────────
// Bill 1 carries a formula-like supplier bill number: the CSV must neutralise it (csvCell.ts).
function supplierBill(i: number): SupplierBill {
  const status = (["received", "approved", "paid", "cancelled"] as const)[i % 4];
  return {
    id: uuid("9", i),
    code: `BIL-${pad(i + 1)}`,
    supplier: { id: SUP_ID, name: "Vietnam Heritage Riverside Hospitality and Transport Joint Stock Company" },
    trip_case: i % 3 === 2 ? null : { id: uuid("8", i), code: `TC-${pad(i + 1)}`, channel: "b2c" },
    bill_number: i === 0 ? "=HYPERLINK(\"http://x.test\",\"click\")" : `VHR/2026/10/${pad(i + 1, 4)}`,
    currency: i % 2 ? "USD" : "VND",
    amount: i % 2 ? "12450.00" : "1250000000",
    issue_date: "2026-09-28",
    due_date: "2026-10-09",
    status,
    notes: null,
    document_file_id: null,
    created_by: person("u-002", i),
    facts_edited_by: null,
    approved_by: status === "approved" || status === "paid" ? person("u-003", 2) : null,
    approved_at: status === "approved" || status === "paid" ? NOW : null,
    paid_at: status === "paid" ? NOW : null,
    cancelled_by: status === "cancelled" ? person("u-003", 2) : null,
    cancelled_at: status === "cancelled" ? NOW : null,
    cancel_reason: status === "cancelled" ? "Duplicate" : null,
    created_at: EARLIER,
    updated_at: NOW,
    paid_amount: status === "paid" ? (i % 2 ? "12450.00" : "1250000000") : "0",
    balance: status === "paid" ? "0" : i % 2 ? "12450.00" : "1250000000",
    live_payouts: status === "paid" ? 1 : 0,
    line_count: 2,
    lines_amount: i % 2 ? "12450.00" : "1250000000",
    overdue: status === "approved",
    approve_blockers: status === "received" ? ["maker_checker"] : [],
    actions: { edit: status === "received", attach: true, approve: false, cancel: status !== "paid" && status !== "cancelled", pay: status === "approved" },
  };
}
const billKpi = (count: number) => ({ count, by_currency: [{ currency: "VND", amount: "3750000000" }, { currency: "USD", amount: "24900.00" }] });
const SUPPLIER_BILLS_SUMMARY: SupplierBillsSummary = {
  to_approve: billKpi(7),
  to_pay: billKpi(6),
  overdue: billKpi(2),
  paid_this_month: billKpi(5),
  bills: { received: 7, approved: 6, paid: 9, cancelled: 2 },
  month_start: "2026-10-01",
  today: "2026-10-23",
};

// ── Trip checks (AA-996 audit slice 1: the list must fit 1440 px with its Status column in view) ─────────────────────
// Worst case for width: long custom check titles, long customer names, a B2B row, overdue and done checks, owners with
// long names and owners without a name.
const CHECK_CODES = ["pre_trip_recheck", "emergency_contact", "insurance", "custom"] as const;
// AA-1364: the "To close" tab of /cases, one completed trip per row, every reason in turn (the widest values: two open
// bills with a long supplier name, a draft invoice without a number, a missing FX rate, a ready row with its button).
function closeQueueRow(i: number): CloseQueueRow {
  const kind = i % 5;
  const bill = (n: number) => ({ id: uuid("q", i * 10 + n), code: `BIL-${pad(7100 + i * 2 + n, 6)}`, status: "approved" as const,
    supplier_name: `${AGENCY_NAMES[n % 4]} Ground Handling and Transport Services`, currency: "USD", amount: "1280.00", due_date: "2026-12-01" });
  return {
    id: uuid("q", i),
    code: `TC-${pad(5100 + i, 6)}`,
    end_date: `2026-11-${pad(1 + (i % 25), 2)}`,
    currency: "USD",
    agency_name: i % 7 === 3 ? null : `${AGENCY_NAMES[i % 4]} International Partner Office ${i}`,
    sales_name: i % 6 === 5 ? null : `${PERSON_NAMES[i % 4]} ${i}`,
    reasons: (
      [["supplier_bills_open", "supplier_not_billed"], ["agency_invoices_open", "agency_not_fully_invoiced"], ["agency_not_invoiced"], ["fx_missing"], []] as const
    )[kind].slice(),
    open_bills: kind === 0 ? [bill(0), bill(1)] : [],
    unbilled_bookings: kind === 0 ? [{ id: uuid("s", i), code: `SB-${pad(6100 + i, 6)}`, status: i % 2 ? "confirmed" : "cancelled",
      supplier_name: `${AGENCY_NAMES[i % 4]} Ground Handling and Transport Services`, amount: "640.00", currency: "USD" }] : [],
    open_invoices: kind === 1 ? [{ id: uuid("v", i), number: i % 2 ? `AINV-2026-${pad(300 + i, 5)}` : null, status: i % 2 ? "issued" : "draft",
      currency: "USD", amount: "2450.00", due_date: i % 2 ? "2026-12-05" : null }] : [],
    fx_missing: kind === 3 ? ["NZD", "SGD"] : [],
    ready: kind === 4,
  };
}

function closeQueue(query: URLSearchParams): CloseQueuePage {
  const rows = range(ROWS).map(closeQueueRow);
  const reason = query.get("reason");
  const picked = reason ? rows.filter((r) => (reason === "ready" ? r.ready : (r.reasons as string[]).includes(reason))) : rows;
  const limit = Number(query.get("limit") || ROWS);
  const count = (key: string) => rows.filter((r) => (key === "ready" ? r.ready : (r.reasons as string[]).includes(key))).length;
  const keys = ["ready", "supplier_bills_open", "supplier_not_billed", "agency_invoices_open", "agency_not_invoiced", "agency_not_fully_invoiced", "fx_missing",
    "case_currency_missing", "not_a_b2b_booking"] as const;
  return { items: picked.slice(0, limit), total: picked.length, limit, offset: 0,
    counts: { all: rows.length, ...Object.fromEntries(keys.map((k) => [k, count(k)])) } as CloseQueuePage["counts"] };
}

// AA-1323: the readiness board, one upcoming B2B trip per row (the widest real values: a long agency name, a trip
// with overdue checks and its suppliers waiting, a ready one, one without a start date).
function tripReadiness(i: number): TripReadiness {
  const ready = i % 4 === 1;
  const open = ready ? 0 : 1 + (i % 3);
  return {
    id: uuid("f", i),
    code: `TC-${pad(4100 + i, 6)}`,
    status: (["confirmed", "supplier_confirming", "pre_departure"] as const)[i % 3],
    start_date: i % 9 === 8 ? null : i === 0 ? "2026-10-24" : `2026-11-${pad(1 + (i % 25), 2)}`,
    end_date: i % 9 === 8 ? null : i === 0 ? "2026-10-28" : `2026-11-${pad(4 + (i % 25), 2)}`,
    agency_name: i % 5 === 2 ? null : `${AGENCY_NAMES[i % 4]} International Partner Office ${i}`,
    sales_name: i % 6 === 5 ? null : `${PERSON_NAMES[i % 4]} ${i}`,
    checks: { total: 3 + (i % 3), open, done: ready ? 2 : 1, not_applicable: ready ? 1 + (i % 3) : 1, overdue: ready ? 0 : i % 2 },
    next_due_date: ready ? null : "2026-09-28",
    supply_state: ready || i % 3 ? "booked" : "pending",
    suppliers_confirmed: ready || i % 3 !== 0,
    ready,
  };
}

function tripCheck(i: number): TripCheck {
  const code = CHECK_CODES[i % 4];
  const b2b = i % 7 === 3;
  return {
    id: uuid("e", i),
    code,
    title: code === "custom" ? "Confirm the private boat transfer and the river-side picnic permit with the harbour office" : "",
    status: i % 5 === 4 ? "done" : "open",
    due_date: i % 6 === 5 ? null : "2026-09-28",
    assignee_ref: i % 3 === 0 ? null : `u-${pad(i % 4, 3)}`,
    assignee: i % 3 === 0 ? null : { id: `u-${pad(i % 4, 3)}`, name: i % 8 === 7 ? null : `${PERSON_NAMES[i % 4]} ${i}` },
    done_by: null,
    done_at: null,
    note: null,
    emergency_contact_name: null,
    emergency_contact_phone: null,
    cleared_at: null,
    created_by: null,
    created_at: EARLIER,
    updated_at: NOW,
    standard: code !== "custom",
    contact_allowed: !b2b,
    trip_case: {
      id: uuid("8", i),
      code: `TC-${pad(i + 1)}`,
      status: "supplier_confirming",
      channel: b2b ? "b2b" : "b2c",
      start_date: "2026-09-28",
      end_date: "2026-10-17",
    },
  };
}
const LIFECYCLE_RUNS: LifecycleRun[] = range(3).map((i) => ({
  id: uuid("f", i),
  kind: i % 2 ? "bk_ops_reminders" : "bk_case_lifecycle",
  status: "succeeded",
  created_by: null,
  created_at: EARLIER,
  started_at: EARLIER,
  finished_at: EARLIER,
  attempt: 1,
  result: i % 2 ? { checks_due_notified: 4, supplier_waiting_notified: 2, payments_notified: 1 } : { mode: "live", moves: { pre_departure: 2 }, blocked: 0 },
  error: null,
}));

// ── Agency billing (AA-1037: Agency billing tabs + an agency invoice; the visual run's fixture) ───────────────────────
// Invented agencies (tenant ids with letters in every group: no long digit run, lesson 179), every billing status
// (ok / warn / past_due), both invoice kinds (AAS- software fee, AAT- tour settlement), both currencies (VND amounts
// are the widest money strings), drafts without a number, an overdue issued invoice, paid and void rows, payments in
// every state and an invented issuing entity with an invented payment line. The admin of staff-me.json holds every
// agency billing permission, so the write and approve controls show.
const AB_AGENCIES: { tenant_id: string; agency_name: string; health: BillingHealth; country: string }[] = [
  { tenant_id: "a1b2c3d4-e5f6-4a7b-8c9d-ab10cdef001a", agency_name: "Lotus Lantern Travel and Heritage Journeys Company Limited", health: "past_due", country: "VN" },
  { tenant_id: "b1b2c3d4-e5f6-4a7b-8c9d-ab10cdef002a", agency_name: "Heron Coast Journeys", health: "warn", country: "TH" },
  { tenant_id: "c1b2c3d4-e5f6-4a7b-8c9d-ab10cdef003a", agency_name: "Blue Bamboo Holidays", health: "ok", country: "VN" },
  { tenant_id: "d1b2c3d4-e5f6-4a7b-8c9d-ab10cdef004a", agency_name: "Northern Pass Tours and Mountain Trekking Specialists", health: "ok", country: "LA" },
  { tenant_id: "e1b2c3d4-e5f6-4a7b-8c9d-ab10cdef005a", agency_name: "Quiet Lagoon Expeditions", health: "ok", country: "KH" },
  { tenant_id: "f1b2c3d4-e5f6-4a7b-8c9d-ab10cdef006a", agency_name: "Paper Crane Family Travel", health: "past_due", country: "VN" },
];
const AB_STATUSES: AgencyInvoiceStatus[] = ["issued", "issued", "draft", "paid", "void"];
const abId = (prefix: string, i: number) => `${prefix}0000000-ab10-4037-8000-f1c7e0a${String(i).padStart(5, "0")}`;

/** One agency invoice: even rows the software fee (USD), odd rows the tour settlement (VND, wider). */
/** AA-1361 decision D4c: the terms of a per-booking invoice, from an invented supplier contract or the AA default. */
function abTermsBasis(i: number): TermsBasis {
  const dmc = i % 2 === 1 ? { contract_id: abId("e", i), supplier: "Lantern Bay Journeys", contract: "2027 rates" } : null;
  return {
    source: dmc ? "mixed" : "aa_default",
    label: dmc ? "DMC terms: Lantern Bay Journeys (deposit); AA default (balance)" : "AA default",
    deposit_pct: dmc ? "40.00" : "30.00",
    deposit_due_on: "2027-03-08",
    balance_days_before_departure: 30,
    balance_due_on: "2027-05-02",
    deposit_pct_set_by: dmc,
    deposit_due_set_by: dmc,
    balance_set_by: null,
  };
}
function agencyInvoice(i: number): AgencyInvoice {
  const settlement = i % 2 === 1;
  const kind: InvoiceKind = settlement ? "settlement" : "saas";
  const status = AB_STATUSES[i % AB_STATUSES.length];
  const agency = AB_AGENCIES[i % AB_AGENCIES.length];
  const n = Math.floor(i / 2) + 1;
  const number = status === "draft" ? null : `${settlement ? "AAT" : "AAS"}-2026-${pad(n)}`;
  const currency = settlement ? "VND" : "USD";
  const total = settlement ? "1284500000" : "1299.00";
  const paid = status === "paid" ? total : status === "issued" && i % 3 === 0 ? (settlement ? "385350000" : "299.00") : "0";
  const balance = status === "issued" ? (settlement ? (i % 3 === 0 ? "899150000" : total) : i % 3 === 0 ? "1000.00" : total) : "0";
  const overdue = status === "issued" && i % 4 === 0 ? 9 + i : 0;
  return {
    id: abId("a", i),
    number,
    party_tenant_id: agency.tenant_id,
    agency_name: agency.agency_name,
    invoice_kind: kind,
    status,
    period_start: settlement ? "2026-09-01" : "2026-10-01",
    period_end: settlement ? "2026-09-30" : "2026-10-31",
    currency,
    subtotal: settlement ? total : "1180.91",
    tax_rate: settlement ? "0.0000" : "0.1000",
    tax_amount: settlement ? "0" : "118.09",
    total,
    paid,
    waiting: status === "issued" && i % 5 === 3 ? (settlement ? "120000000" : "500.00") : "0",
    balance,
    overdue_days: overdue,
    issued_on: status === "draft" ? null : "2026-10-01",
    due_date: status === "draft" ? null : overdue ? "2026-10-14" : "2026-10-31",
    issued_by: status === "draft" ? null : "u-002",
    issued_at: status === "draft" ? null : EARLIER,
    e_invoice_no: status === "paid" ? `DEMO-EINV-${pad(n, 4)}` : null,
    staff_note: null,
    void_reason: status === "void" ? "Billed twice for the same month; the corrected invoice replaces it" : null,
    footer_wording: settlement ? null : "Invented footer: tax treatment wording printed under the totals of the software fee invoice.",
    issuer: { code: "DEMO-ISSUER", legal_entity: AB_ENTITY_NAME, payment_instructions: AB_PAYMENT_LINE },
    bill_to: { legal_entity_name: agency.agency_name, agency_name: agency.agency_name, tax_id: "DEMO-TAX-0420", billing_country: agency.country },
    source: i % 7 === 6 ? "staff" : "job",
    created_at: EARLIER,
    // AA-1361: every other settlement row is a per-booking invoice (its role and an invented booking code show in
    // the Period column instead of the month).
    ...(settlement && i % 4 === 1
      ? {
          source_hold_id: abId("c", i),
          booking_code: `TC-00${pad(400 + i, 4)}`,
          booking_id: abId("d", i),
          booking_role: (["deposit", "balance", "full"] as const)[i % 3],
          terms_basis: abTermsBasis(i),
        }
      : { source_hold_id: null, booking_code: null, booking_id: null, booking_role: null, terms_basis: null }),
  };
}
const AB_ENTITY_NAME = "Example Issuer Trading and Travel Services Company Limited";
const AB_PAYMENT_LINE = "Bank transfer to Example Bank, account name Example Issuer, account EXAMPLE-ACCOUNT-01; put the invoice number in the reference.";

function agencyPayment(i: number): AgencyPayment {
  const inv = agencyInvoice((i * 3) % ROWS);
  const status: AgencyPaymentStatus = (["recorded", "approved", "rejected"] as const)[i % 3];
  return {
    id: abId("b", i),
    invoice_id: inv.id,
    invoice_number: inv.number ?? `AAS-2026-${pad(i + 1)}`,
    invoice_kind: inv.invoice_kind,
    agency_name: inv.agency_name,
    amount: inv.currency === "VND" ? "385350000" : "299.00",
    currency: inv.currency,
    method: (["bank_transfer", "cash", "card_offline", "other"] as const)[i % 4],
    received_on: "2026-10-12",
    reference: `Example Bank transfer DEMO-REF-${pad(i + 1, 4)}`,
    document_ref: `Bank statement line DEMO-STMT-${pad(i + 1, 4)}`,
    note: null,
    status,
    // Row 4 was recorded by the signed-in admin: "Another person approves" instead of the buttons.
    recorded_by: i === 3 ? "u-layout" : `u-${pad((i % 4) + 1, 3)}`,
    recorded_at: EARLIER,
    ...decided(status),
  };
}

/** AA-1321: who decided a payment, by name, and when. */
function decided(status: AgencyPaymentStatus): Pick<AgencyPayment,
  "approved_by" | "approved_by_name" | "approved_at" | "rejected_by" | "rejected_by_name" | "rejected_at" | "reject_reason" | "owner_self_approved"> {
  const approved = status === "approved", rejected = status === "rejected";
  return {
    approved_by: approved ? "cog:invented-checker" : null,
    approved_by_name: approved ? "Marlow Checker" : null,
    approved_at: approved ? "2026-10-13T02:15:00Z" : null,
    rejected_by: rejected ? "cog:invented-checker" : null,
    rejected_by_name: rejected ? "Marlow Checker" : null,
    rejected_at: rejected ? "2026-10-13T02:15:00Z" : null,
    reject_reason: rejected ? "Not on the bank statement of the received date" : null,
    owner_self_approved: false,
  };
}

/** The agency invoice page: AAS- = the software fee, AAT- = the tour settlement; issued and 9 days overdue.
 *  AA-1216: a ref starting with DRAFT- is a draft without a number (Issue invoice and Remove line stop at a confirm). */
function agencyInvoiceDetail(ref: string): AgencyInvoiceDetail {
  const draft = ref.toUpperCase().startsWith("DRAFT-");
  const settlement = ref.toUpperCase().startsWith(draft ? "DRAFT-AAT" : "AAT");
  const base = agencyInvoice(settlement ? 1 : 0);
  const currency = base.currency;
  const lines: AgencyInvoiceLine[] = settlement
    ? range(6).map((i) => ({
        line_no: i + 1,
        line_role: (["deposit", "balance", "full", "cancellation_fee", "deposit", "adjustment"] as const)[i],
        product: null,
        plan_key: null,
        source_hold_id: i < 5 ? abId("c", i) : null,
        trip_case_code: i < 5 ? `TC-${pad(i + 1)}` : null,
        description: i < 5 ? `Invented Highlands and Hidden Lagoons Discovery Journey ${i + 1}, departure 14 Jan 2027, 4 travellers` : "Goodwill credit agreed with the agency",
        quantity: "1",
        unit_price: i < 5 ? "256900000" : "-1000000",
        amount: i < 5 ? "256900000" : "-1000000",
        voided: i === 4,
      }))
    : [
        { role: "subscription", product: "content", plan: "content.starter", text: "Content studio, starter plan, October 2026", qty: "1", unit: "299.00" },
        { role: "extra_seats", product: "content", plan: "content.starter", text: "Extra staff seats above the plan, October 2026", qty: "7", unit: "125.13" },
        { role: "adjustment", product: null, plan: null, text: "First-month onboarding discount agreed in the invented contract", qty: "1", unit: "-1.00" },
      ].map((l, i) => ({
        line_no: i + 1,
        line_role: l.role,
        product: l.product,
        plan_key: l.plan,
        source_hold_id: null,
        trip_case_code: null,
        description: l.text,
        quantity: l.qty,
        unit_price: l.unit,
        amount: (Number(l.qty) * Number(l.unit)).toFixed(2),
        voided: false,
      }));
  const pay = (i: number, status: AgencyPaymentStatus, by: string): AgencyPayment => ({
    ...agencyPayment(i),
    invoice_id: base.id,
    invoice_number: ref,
    invoice_kind: base.invoice_kind,
    agency_name: base.agency_name,
    currency,
    amount: settlement ? "385350000" : "299.00",
    status,
    recorded_by: by,
    recorded_by_name: "Wren Recorder",
    ...decided(status),
  });
  if (draft) {
    return {
      ...base,
      id: ref,
      number: null,
      status: "draft",
      overdue_days: 0,
      issued_on: null,
      due_date: null,
      issued_by: null,
      issued_at: null,
      issuer: null,
      bill_to: null,
      footer_wording: null,
      tax_rate: "0",
      tax_amount: "0",
      subtotal: base.total,
      e_invoice_no: null,
      paid: "0",
      waiting: "0",
      balance: "0",
      lines,
      payments: [],
      reminders: [],
    };
  }
  // AA-1321: AAS-2026-000900 is paid (one payment approved by a second person, one self-approved by the business owner
  // whose name is not in the directory); AAS-2026-000901 is paid with a zero total, so no payment was needed.
  if (ref === "AAS-2026-000900" || ref === "AAS-2026-000901") {
    const zero = ref.endsWith("1");
    return {
      ...base,
      number: ref,
      status: "paid",
      ...(zero ? { subtotal: "0.00", tax_amount: "0.00", total: "0.00" } : {}),
      paid: zero ? "0" : base.total,
      waiting: "0",
      balance: "0",
      overdue_days: 0,
      issued_by_name: "Wren Recorder",
      lines,
      payments: zero ? [] : [
        { ...pay(0, "approved", "cog:invented-recorder"), amount: "1000.00" },
        { ...pay(1, "approved", "cog:invented-owner"), recorded_by_name: null, approved_by: "cog:invented-owner", approved_by_name: null, owner_self_approved: true },
      ],
      reminders: [],
    };
  }
  return {
    ...base,
    number: ref,
    issued_by_name: "Wren Recorder",
    status: "issued",
    overdue_days: 9,
    due_date: "2026-10-14",
    e_invoice_no: null,
    lines,
    payments: [pay(0, "approved", "u-002"), pay(1, "recorded", "u-002"), pay(2, "rejected", "u-004")],
    reminders: [
      { step_days: 1, step_kind: "reminder", days_overdue: 1, outcome: "sent", skip_reason: null, sent_to: "staff.inbox@example.test", redirected: true, created_at: NOW },
      { step_days: 7, step_kind: "reminder", days_overdue: 7, outcome: "skipped", skip_reason: "no_billing_email", sent_to: null, redirected: false, created_at: NOW },
    ],
  };
}

const AB_SUMMARY: AgencyBillingSummary = {
  by_currency: [
    { currency: "USD", drafts: 4, open: "18450.00", overdue: "3897.00", waiting: "500.00" },
    { currency: "VND", drafts: 2, open: "8991500000", overdue: "1284500000", waiting: "120000000" },
  ],
};
const AB_NOTHING_OVERDUE: Record<string, string> = {};
const AB_STATUS_ROWS: BillingStatusRow[] = AB_AGENCIES.map((a, i): BillingStatusRow => ({
  tenant_id: a.tenant_id,
  agency_name: a.agency_name,
  partner_status: a.health === "past_due" ? "suspended" : "active",
  status: a.health,
  oldest_overdue_days: a.health === "ok" ? 0 : a.health === "warn" ? 3 : 21 + i,
  overdue_invoices: a.health === "ok" ? 0 : a.health === "warn" ? 1 : 3,
  // The API sends a JSON object; one row keeps the string form the view may send (overdueText reads both).
  overdue_amount: a.health === "ok" ? AB_NOTHING_OVERDUE : i === 5 ? JSON.stringify({ USD: "1299.00", VND: "1284500000" }) : { USD: "3897.00", VND: "2569000000" },
  paid_through: i % 3 === 2 ? null : "2026-10-31",
  warn_after_days: i === 1 ? 1 : 7,
  suspend_after_days: i === 1 ? 2 : 21,
}));
const AB_RUNS: DraftRun[] = range(3).map((i) => ({
  id: abId("d", i),
  kind: i % 2 ? "bk_settlement_draft" : "bk_saas_invoice_draft",
  status: "succeeded",
  payload: { period: i % 2 ? "2026-09" : "2026-10", trigger: "schedule" },
  result: { agencies: 6, drafted: 4, failed: 0 },
  error: null,
  created_by: "system:schedule",
  created_at: EARLIER,
  finished_at: EARLIER,
}));
const AB_ENTITIES: BillingEntity[] = [
  {
    id: abId("e", 0),
    code: "DEMO-ISSUER",
    legal_entity: AB_ENTITY_NAME,
    tax_code: "DEMO-TAX-0001",
    registered_office: "12 Invented Riverside Street, Example Ward, Example City",
    country_iso2: "VN",
    invoice_inbox: "invoices@example.test",
    payment_instructions: AB_PAYMENT_LINE,
    is_default: true,
    active: true,
  },
  {
    id: abId("e", 1),
    code: "DEMO-ISSUER-TWO",
    legal_entity: "Second Example Issuer Regional Services Limited",
    tax_code: null,
    registered_office: null,
    country_iso2: "TH",
    invoice_inbox: null,
    payment_instructions: null,
    is_default: false,
    active: true,
  },
  {
    id: abId("e", 2),
    code: "DEMO-OLD",
    legal_entity: "Former Example Issuer Company",
    tax_code: null,
    registered_office: null,
    country_iso2: "VN",
    invoice_inbox: null,
    payment_instructions: null,
    is_default: false,
    active: false,
  },
];
const AB_TAX_RULES: TaxRule[] = [
  { id: abId("f", 0), code: "VAT10-SAAS-VN", invoice_kind: "saas", recipient_country: "VN", rate: "0.1000", line_wording: "VAT 10% on the software fee (invented wording)", footer_wording: "Invented footer wording for the domestic software fee.", effective_from: "2026-07-01", effective_to: null, active: true },
  { id: abId("f", 1), code: "EXPORT-ZERO", invoice_kind: "saas", recipient_country: null, rate: "0.0000", line_wording: "Service supplied abroad, zero rate (invented wording)", footer_wording: null, effective_from: "2026-07-01", effective_to: null, active: true },
  { id: abId("f", 2), code: "SETTLEMENT-NONE", invoice_kind: "settlement", recipient_country: null, rate: "0.0000", line_wording: "No tax line on the tour settlement", footer_wording: null, effective_from: "2026-07-01", effective_to: "2026-12-31", active: false },
];
const AB_TERMS: BillingTerms[] = [
  { id: abId("1", 0), party_tenant_id: null, agency_name: null, deposit_pct: "0.3000", balance_days_before_departure: 45, saas_due_days: 14, settlement_due_days: 7, warn_after_days: 7, suspend_after_days: 21, saas_currency: "USD" },
  { id: abId("1", 1), party_tenant_id: AB_AGENCIES[1].tenant_id, agency_name: AB_AGENCIES[1].agency_name, deposit_pct: "0.3000", balance_days_before_departure: 30, saas_due_days: 14, settlement_due_days: 7, warn_after_days: 1, suspend_after_days: 2, saas_currency: "USD" },
  { id: abId("1", 2), party_tenant_id: AB_AGENCIES[3].tenant_id, agency_name: AB_AGENCIES[3].agency_name, deposit_pct: "0.2500", balance_days_before_departure: 60, saas_due_days: 30, settlement_due_days: 14, warn_after_days: 14, suspend_after_days: 45, saas_currency: "USD" },
];
const AB_CLAUSES: TermsClause[] = [
  {
    id: abId("2", 0),
    code: "price_error",
    position: 10,
    title: "Clearly wrong prices",
    body: "When a price shown to the agency is clearly wrong (for example a missing digit), AA tells the agency within two working days and offers the corrected price.\nThe agency may then cancel the booking free of charge within the window below.",
    free_cancel_days: 3,
    status: "approved",
    version: 2,
    updated_at: EARLIER,
    updated_by: "u-002",
    approved_by: "u-layout",
    approved_at: NOW,
  },
  {
    id: abId("2", 1),
    code: "late_payment",
    position: 20,
    title: "Late payment and new holds",
    body: "Past the suspend days of the agency's payment terms, new booking holds are paused until the overdue invoices are paid and approved.",
    free_cancel_days: null,
    status: "draft",
    version: 1,
    updated_at: NOW,
    updated_by: "u-002",
    approved_by: null,
    approved_at: null,
  },
];

export type FixtureAnswer = { status: number; body: unknown };

const ok = (body: unknown): FixtureAnswer => ({ status: 200, body });

/**
 * The answer for one BFF request (`path` = the part after `/api/booking/`, without the query string), or null when
 * no fixture covers it — the spec then fails the test, so a page that starts calling a new endpoint is noticed.
 */
// ── AA-1074: Costs & profit (invented agencies, suppliers and tours) ───────────────────────────────────────────
const FIN_AGENCIES = ["Harbourlight Tours", "Fernhill Holidays", "Mapleway Tours", "Quietcove Agency"];
const FIN_DAY = (i: number) => `2026-12-${pad((i % 27) + 1, 2)}`;

function caseProfit(i: number): CaseProfit {
  const revenue = 900 + (i % 7) * 150;
  const cost = 520 + (i % 5) * 90;
  return {
    trip_case_id: `c0000000-0000-4000-8000-${pad(i, 12)}`, code: `TC-${pad(4100 + i)}`, status: "confirmed",
    start_date: FIN_DAY(i), agency_name: FIN_AGENCIES[i % 4]!, departure_id: null, trip_plan_source_id: `tour-${i % 9}`,
    currency: i % 3 === 0 ? "EUR" : "USD", cancelled: i % 11 === 5, revenue: `${revenue * (i % 3 === 0 ? 0.8 : 1)}.00`,
    revenue_usd: `${revenue}.00`, quoted_cost_usd: `${cost}.00`, planned_cost_usd: `${cost}.00`,
    actual_cost_usd: i % 2 ? `${cost + 14}.00` : "0.00", shared_cost_usd: "60.00", cost_basis: i % 4 === 3 ? "quote" : "bookings",
    cost_usd: `${cost + 60}.00`, profit_usd: `${revenue - cost - 60}.00`, planned_profit_usd: `${revenue - cost - 60}.00`,
    profit: `${revenue - cost - 60}.00`, margin: ((revenue - cost - 60) / revenue).toFixed(4), unbilled_bookings: i % 3,
    fx_missing: false,
  };
}

function departureProfit(i: number): DepartureProfit {
  return {
    departure_id: `d0000000-0000-4000-8000-${pad(i, 12)}`, trip_plan_source_id: `tour-${i % 9}`,
    tour_title: i % 7 === 3 ? null : `Invented Highlands and Hidden Lagoons Discovery Journey ${(i % 9) + 1}`, start_date: FIN_DAY(i),
    status: i % 6 === 2 ? "guaranteed" : "scheduled", capacity: 16, sold_seats: 4 + (i % 9), cases: 2 + (i % 3),
    revenue_usd: "4200.00", case_cost_usd: "1900.00", shared_cost_usd: "960.00", cost_usd: "2860.00", profit_usd: "1340.00",
    profit_per_seat_usd: "167.50", margin: "0.3190", fx_missing: false,
  };
}

function financeDeparture(i: number): FinanceDeparture {
  const p = departureProfit(i);
  return { id: p.departure_id, start_date: p.start_date, status: p.status, capacity: p.capacity, trip_plan_source_id: p.trip_plan_source_id,
    tour_title: p.tour_title, sold_seats: p.sold_seats, cases: p.cases, shared_cost_lines: 1 + (i % 3), revenue_usd: p.revenue_usd, cost_usd: p.cost_usd,
    profit_usd: p.profit_usd, profit_per_seat_usd: p.profit_per_seat_usd, margin: p.margin, fx_missing: false };  // prettier-ignore
}

/** S309 UAT: a supplier booking asked and not answered (the Today tile "Supplier answers pending" counts these; the
 *  list on /suppliers?bookings=requested shows them). Invented names only. */
const ANSWERS_PENDING = 6; // = the summary's `requested` below: the tile equals the list it opens
function requestedBooking(i: number): SupplierBooking {
  const supplier = [{ id: "s-41", code: "SUP-000041", name: "Kestrel Coaches" }, { id: "s-42", code: "SUP-000042", name: "Invented Lagoon Lodge" }][i % 2]!;
  return {
    id: `sb000000-0000-4000-8000-${pad(i, 12)}`, code: `SB-${pad(950 + i)}`,
    trip_case: { id: `c-${i}`, code: `TC-${pad(4300 + i)}`, status: "supplier_confirming" }, channel: "b2b", version_item_id: null,
    item_position: i + 1, supplier, hotel_room_type_id: null, service_id: null,
    item_description: i % 2 ? "Riverside lodge, two nights" : "Coach day, 29 seats", service_date: `2026-11-${pad(10 + i, 2)}`,
    nights: i % 2 ? 2 : null, pax: 4, net_amount: null, net_currency: null, status: "requested", live: true,
    requested_at: `2026-10-${pad(15 + i, 2)}T03:00:00+00:00`, requested_by: { id: "u-layout", name: "Layout Tester" },
    confirmed_at: null, confirmed_by: null, confirmation_ref: null, hotel_confirmation_ref: null, declined_at: null,
    decline_code: null, cancelled_at: null, cancel_reason: null, voucher_file_id: null, b2b_line: null, notes: null,
    service_time: null, pickup_point: null, dropoff_point: null, voucher_note: null, supplier_cancel_fee: null,
    supplier_cancel_fee_currency: null, quote_part_id: null, quantity: null, tour_day: null, files: [],
    created_at: "2026-10-12T03:00:00+00:00", updated_at: "2026-10-15T03:00:00+00:00",
  };  // prettier-ignore
}

function departureCosts(id: string): DepartureCosts {
  return {
    departure: { id, trip_plan_source_id: "tour-3", tour_title: "Invented Highlands and Hidden Lagoons Discovery Journey 4", start_date: "2026-12-14", capacity: 16, status: "scheduled", sold_seats: 10 },
    shared_costs: [0, 1].map((i) => ({
      id: `e0000000-0000-4000-8000-${pad(i, 12)}`, departure_id: id, supplier: { id: "s-1", code: "SUP-000041", name: "Kestrel Coaches" },
      service: { id: "sv-1", code: "SVC-000210", title: "Coach day, 29 seats" }, supplier_rate_id: i ? null : "r-1",
      item_description: i ? "Temple entrance for the group" : "Coach day, 29 seats", service_date: "2026-12-14",
      basis: i ? "person" : "group", quantity: i ? 1 : 2, pricing: i ? "manual" : "rate", unit_amount: i ? "12.50" : "480.00",
      net_amount: i ? "125.00" : "960.00", currency: "USD", priced_for_pax: 10, priced_at: "2026-11-10T08:00:00+00:00",
      frozen_at: i ? null : "2026-11-10T09:00:00+00:00",
      supplier_booking: i ? null : { id: "b-1", code: "SB-000812", status: "requested", order_code: "PO-000031" },
      status: "active", cancel_reason: null, notes: null, planned_usd: i ? "125.00" : "960.00", billed: false, billed_usd: null,
      cost_usd: i ? "125.00" : "960.00", actions: { edit: !!i, order: !!i, remove: !!i },
    })),
    cases: [0, 1, 2].map((i) => ({
      trip_case_id: `c-${i}`, code: `TC-${pad(4200 + i)}`, status: "confirmed", agency_name: FIN_AGENCIES[i]!, currency: "USD",
      revenue: "1400.00", revenue_usd: "1400.00", planned_cost_usd: "780.00", actual_cost_usd: "0.00", shared_cost_usd: "325.50",
      cost_usd: "945.50", profit_usd: "454.50", margin: "0.3246", unbilled_bookings: 1, fx_missing: false, cancelled: false, seats: 3 + i,
    })),
    bills: [{ id: "bl-1", code: "BIL-000077", status: "received", currency: "USD", amount: "960.00", bill_number: "KC-2026-118", supplier_name: "Kestrel Coaches" }],
    totals_usd: { shared_planned: "1085.00", shared_billed: "0", shared_cost: "1085.00", revenue: "4200.00", case_cost: "1900.00",
      cost: "2985.00", profit: "1215.00", profit_per_seat: "121.50", margin: "0.2893", fx_missing: false },
  };
}

function supplierOrder(i: number): SupplierOrder {
  const states = ["draft", "sent", "partly_confirmed", "confirmed", "cancelled"] as const;
  const state = states[i % 5]!;
  return {
    id: `f0000000-0000-4000-8000-${pad(i, 12)}`, code: `PO-${pad(30 + i)}`,
    supplier: { id: "s-2", code: "SUP-000052", name: i % 2 ? "Orchid Stays" : "Kestrel Coaches", email: "reservations@example.test" },
    currency: "USD", service_month: "2026-12-01", status: state === "partly_confirmed" || state === "confirmed" ? "sent" : state, state,
    total_net: state === "draft" ? null : "1240.00", live_net: "1240.00", sent_to: state === "draft" ? null : "reservations@example.test",
    redirected: true, sent_at: state === "draft" ? null : "2026-11-10T09:00:00+00:00", send_error: null, note: null, cancel_reason: null,
    created_at: "2026-11-09T09:00:00+00:00", lines: 2 + (i % 4), line_counts: { pending: 2 },
    actions: { send: state === "draft", cancel: state !== "cancelled", remove_lines: state === "draft" },
  };
}

function orderLines(): OrderLine[] {
  return [0, 1, 2].map((i) => ({
    id: `b-${i}`, code: `SB-${pad(900 + i)}`, status: i ? "requested" : "confirmed", item_description: i === 2 ? "Coach day, 29 seats" : "Riverside lodge, two nights",
    service_date: FIN_DAY(i), nights: i === 2 ? null : 2, pax: 2 + i, net_amount: `${300 + i * 20}.00`, net_currency: "USD",
    confirmation_ref: i ? null : "RL-4471", trip_case_code: i === 2 ? null : `TC-${pad(4200 + i)}`, departure_start_date: i === 2 ? "2026-12-14" : null,
  }));
}

function financeAnswer(p: string, seg: string[]): FixtureAnswer | null {
  const totals = { revenue_usd: "48200.00", cost_usd: "31060.00", profit_usd: "17140.00", margin: "0.3556", fx_missing: false };
  // AA-1318: the case totals say how many cases have a cost, and the margin of those alone
  if (p === "finance/profit/cases") return ok({ items: range(ROWS).map(caseProfit), total: 41, limit: 200, offset: 0, totals: { ...totals, planned_cost_usd: "30100.00", actual_cost_usd: "12880.00", costed: 38, uncosted: 3, margin_costed_only: "0.3120" } });
  if (p === "finance/profit/departures") return ok({ items: range(12).map(departureProfit), total: 12, limit: 200, offset: 0, totals });
  if (p === "finance/profit/agencies")
    return ok({ items: range(8).map((i): AgencyProfitMonth => ({ partner_id: `p-${i % 4}`, agency_name: FIN_AGENCIES[i % 4]!, travel_month: i < 4 ? "2026-12-01" : "2027-01-01", cases: 3 + i, cancelled_cases: i % 3 === 1 ? 1 : 0, revenue_usd: "6200.00", cost_usd: "4100.00", profit_usd: "2100.00", margin: "0.3387", fx_missing: false })), total: 8, totals });  // prettier-ignore
  if (p === "finance/departures") return ok({ items: range(12).map(financeDeparture), total: 12, limit: 100, offset: 0 });
  if (seg[0] === "departures" && seg[2] === "costs" && seg.length === 3) return ok(departureCosts(seg[1]!));
  if (p === "supplier-orders") return ok({ items: range(10).map(supplierOrder), total: 10, limit: 100, offset: 0 });
  if (seg[0] === "supplier-orders" && seg.length === 2) return ok({ ...supplierOrder(1), lines: orderLines() });
  return null;
}

// AA-1394: the business owner's Today. The layout fixture's admin is not the business owner (viewer null); the
// preview (?preview=true, the page's /today?view=owner) answers her page with invented decisions, funnel and pilots.
export const OWNER_NONE: OwnerToday = { contract: "owner_today.v1", viewer: null, as_of: CLOCK };
const decision = (kind: Decision["kind"], ref: string, label: string, extra: Partial<Decision> = {}): Decision => ({
  id: `${kind}:${ref}`, kind, ref, label, href: "/billing", detail: null, amount: null, change: null, version: null, text: null,
  since: EARLIER, due_at: null, ...extra,
});
export const OWNER_TODAY: OwnerToday = {
  ...OWNER_NONE,
  viewer: "preview",
  month: { from: "2026-10-01", to: "2026-10-31" },
  decide: [
    { key: "price_versions_to_approve", capability: "price_version.approve", available: true, count: 2, oldest_at: EARLIER, href: "/pricing/workbench?pending_versions=me", items: [
      decision("price_version", "pv-3", "Invented Bay and Lantern Islands Slow Journey with a long tour title", { href: "/pricing/workbench?tour=tour-1&tab=versions&version=pv-3", version: 3,
        price_change: { travel_from: "2027-04-01", travel_to: "2027-10-31", added: 1, up: 2, down: 0, removed: 0, before: null, after: null, currency: null } }),
      decision("price_version", "pv-5", "Invented Ridge Trek", { href: "/pricing/workbench?tour=tour-1&tab=versions&version=pv-5", version: 5,
        price_change: { travel_from: "2026-06-01", travel_to: "2026-09-30", added: 0, up: 1, down: 0, removed: 0, before: "900.00", after: "950.00", currency: "USD" } }),
    ] },
    { key: "supplier_bills_to_pay", capability: "payout.write", available: true, count: 2, oldest_at: EARLIER, href: "/billing?bill_status=approved&approvable=me", items: [
      decision("bill_pay", "SB-0912", "Riverside Lodge Company with a long invented trading name", { detail: "SB-0912 · RL-2026-118", amount: { value: "28500000.00", currency: "VND", usd: "1120.00" }, due_at: "2026-10-25" }),
      decision("bill_pay", "SB-0913", "Coach Partners", { detail: "SB-0913 · CP-77", amount: { value: "640.00", currency: "THB", usd: null } }),
    ] },
    { key: "supplier_bills_to_approve", capability: "bill.approve", available: true, count: 0, oldest_at: null, href: "/billing?bill_status=received&approvable=me", items: [] },
    { key: "supplier_bank_to_approve", capability: "supplier_bank.approve", available: true, count: 1, oldest_at: EARLIER, href: "/suppliers?bank=pending&approvable=me", items: [
      decision("bank", "SUP-0042", "Lantern Bay Journeys", { href: "/suppliers/SUP-0042?tab=bank", detail: "VND", change: { before: "ACB •••• 1234", after: "Vietcombank •••• 6789" } }),
    ] },
    { key: "terms_clauses_to_approve", capability: "terms_clause.approve", available: true, count: 1, oldest_at: EARLIER, href: "/agency-billing?tab=settings&clauses=to_approve", items: [
      decision("terms_clause", "price_error", "Price errors", { href: "/agency-billing?tab=settings&clauses=to_approve", detail: "Version 3", change: { before: null, after: "Price errors (version 3)" }, version: 3, text: "If a price shown to an agency is plainly wrong, AA may correct it before the booking is confirmed." }),
    ] },
    { key: "agency_prices_to_approve", capability: "pricing.approve", available: true, count: 7, oldest_at: EARLIER, href: "/pricing/agency-tiers", items: range(5).map((i) =>
      decision("tier_discount", uuid("d", i), `Tier ${["Gold", "Silver", "Standard", "Gold", "Silver"][i]}`, { href: "/pricing/agency-tiers", detail: "From 2026-11-01", change: { before: `${i}%`, after: `${i + 3}%` } }),
    ) },
    { key: "billing_changes_to_approve", capability: "billing_config.approve", available: true, count: 1, oldest_at: EARLIER, href: "/agency-billing?tab=settings&approvable=me", items: [] },
  ],
  funnel: { available: true, from: "2026-10-01", to: "2026-10-31", quotes: 48, quotes_href: "/b2b-desk?tab=quotes&from=2026-10-01&to=2026-10-31&test=1",
    holds: 17, holds_href: "/b2b-desk?tab=holds&from=2026-10-01&to=2026-10-31&test=1", booked: 9, booked_href: "/cases?source=crm&from=2026-10-01&to=2026-10-31" },
  sellable: { available: true, degraded: false, sellable: 41, served: 63, sellable_href: "/pricing/workbench?next_step=done", served_href: "/pricing/workbench?served=true",
    countries: ["Vietnam", "Cambodia", "Laos", "Thailand"].map((country, i) => ({
      country, served: 24 - i * 5, sellable: 17 - i * 4, href: `/pricing/workbench?country=${country}&next_step=done`,
      served_href: `/pricing/workbench?country=${country}&served=true`,
    })) },
  pilots: { available: true, agencies: [
    { partner_id: uuid("a", 0), tenant_id: uuid("t", 0), agency_name: "Lanternfield Travel 1", status: "active", tier_code: "standard", holds_active: 3, bookings: 5, invoices_open: { count: 2, href: `/agency-billing?tab=invoices&status=issued&tenant=${uuid("t", 0)}` }, invoices_overdue: { count: 1, href: `/agency-billing?tab=invoices&status=overdue&tenant=${uuid("t", 0)}` } },
  ] },
};

// AA-1159: the My work band (one tile per queue of the admin fixture's capabilities; invented numbers).
// AA-1318 (My work v2, open_items.v1): every tile also carries its band, severity, late / due_today and due_at; the
// Today read (?items=5) adds the named items of the queues that list them. The overdue checks (2 + 1 items) and the
// overdue bill (1 item) are drawn by name; the larger queues are one row each.
export const MY_WORK: MyWorkSummary = {
  contract: "open_items.v1",
  app: "booking",
  as_of: "2026-10-23T01:55:00Z",
  role: "admin",
  generated_at: "2026-10-23T01:55:00Z",
  tiles: [
    { key: "my_open_cases", capability: "trip_case.write", group: "work", filter: { tab: "mine", status: "discovery,building" }, available: true, count: 4, oldest_at: "2026-09-02T03:00:00Z", earliest_due: null, days: null, band: "do", severity: "info", late: null, due_today: null, due_at: null, counts_toward_total: true },
    { key: "trip_checks_overdue", capability: "ops.read", group: "work", filter: { due: "overdue", owner: "me" }, available: true, count: 2, oldest_at: null, earliest_due: "2026-10-12", days: null, band: "late", severity: "danger", late: 2, due_today: 0, due_at: "2026-10-12", items: [{ id: "check:c-1", label: "TC-000001", reason: "Call the invented river lodge", href: "/cases/TC-000001?tab=checks", since: null, due_at: "2026-10-12" }, { id: "check:c-2", label: "TC-000002", reason: "Confirm the invented ferry", href: "/cases/TC-000002?tab=checks", since: null, due_at: "2026-10-20" }], counts_toward_total: true },
    // AA-1190: the overdue checks nobody owns
    { key: "trip_checks_unassigned", capability: "ops.write", group: "work", filter: { due: "overdue", owner: "none" }, available: true, count: 1, oldest_at: null, earliest_due: "2026-10-10", days: null, band: "late", severity: "danger", late: 1, due_today: 0, due_at: "2026-10-10", items: [{ id: "check:c-3", label: "TC-000003", reason: "Travel insurance", href: "/cases/TC-000003?tab=checks", since: null, due_at: "2026-10-10" }], counts_toward_total: true },
    { key: "b2b_on_request", capability: "b2b_desk.read", group: "work", filter: {}, available: true, count: 0, oldest_at: null, earliest_due: null, days: null, band: "do", severity: "none", late: 0, due_today: 0, due_at: null, items: [], counts_toward_total: true },
    { key: "supplier_bills_overdue", capability: "bill.read", group: "work", filter: { bill_status: "open", bill_due: "overdue" }, available: true, count: 1, oldest_at: null, earliest_due: "2026-10-01", days: null, band: "late", severity: "danger", late: 1, due_today: 0, due_at: "2026-10-01", items: [{ id: "bill:SB-000201", label: "SB-000201", reason: "Mekong Riverside Co.", href: "/billing?bill=SB-000201", since: "2026-09-20T02:00:00Z", due_at: "2026-10-01" }], counts_toward_total: true },
    { key: "supplier_bills_due_soon", capability: "bill.read", group: "work", filter: { bill_status: "open", bill_due: "soon" }, available: true, count: 3, oldest_at: null, earliest_due: "2026-10-23", days: 3, band: "due_today", severity: "warn", late: 0, due_today: 1, due_at: "2026-10-23", counts_toward_total: true },
    { key: "agency_invoices_overdue", capability: "agency_billing.read", group: "work", filter: { status: "overdue" }, available: false, count: null, oldest_at: null, earliest_due: null, days: null, band: "do", severity: "none", late: null, due_today: null, due_at: null, items: [], counts_toward_total: true },
    { key: "contracts_ending_soon", capability: "supply.write", group: "work", filter: { contracts: "ending" }, available: true, count: 2, oldest_at: null, earliest_due: "2026-12-31", days: 60, band: "do", severity: "info", late: 0, due_today: 0, due_at: "2026-12-31", counts_toward_total: true },
    { key: "supplier_bills_to_approve", capability: "bill.approve", group: "approve", filter: { bill_status: "received", approvable: "me" }, available: true, count: 5, oldest_at: "2026-10-15T09:30:00Z", earliest_due: null, days: null, band: "decide", severity: "warn", late: null, due_today: null, due_at: null, counts_toward_total: true },
    { key: "supplier_bills_to_pay", capability: "payout.write", group: "approve", filter: { bill_status: "approved", approvable: "me" }, available: true, count: 2, oldest_at: null, earliest_due: "2026-11-05", days: null, band: "decide", severity: "warn", late: null, due_today: null, due_at: null, counts_toward_total: true },
    { key: "agency_payments_to_approve", capability: "agency_payment.approve", group: "approve", filter: { tab: "payments", approvable: "me" }, available: true, count: 1, oldest_at: "2026-10-21T02:00:00Z", earliest_due: null, days: null, band: "decide", severity: "warn", late: null, due_today: null, due_at: null, counts_toward_total: true },
    { key: "stop_sales_to_review", capability: "stop_sale.approve", group: "approve", filter: { review: "me" }, available: true, count: 2, oldest_at: "2026-10-20T04:00:00Z", earliest_due: null, days: null, band: "decide", severity: "warn", late: null, due_today: null, due_at: null, counts_toward_total: true },
    // AA-1190: the price version, add-on, season and holiday approvals (zero tiles fold into one line)
    { key: "price_versions_to_approve", capability: "price_version.approve", group: "approve", filter: { pending_versions: "me" }, available: true, count: 2, oldest_at: "2026-10-19T02:00:00Z", earliest_due: null, days: null, band: "decide", severity: "warn", late: null, due_today: null, due_at: null, counts_toward_total: true },
    { key: "addons_to_publish", capability: "addon.approve", group: "approve", filter: { approvable: "me" }, available: true, count: 0, oldest_at: null, earliest_due: null, days: null, band: "decide", severity: "none", late: null, due_today: null, due_at: null, counts_toward_total: true },
    { key: "season_changes_to_approve", capability: "season.approve", group: "approve", filter: { approvable: "me" }, available: true, count: 1, oldest_at: "2026-10-18T02:00:00Z", earliest_due: null, days: null, band: "decide", severity: "warn", late: null, due_today: null, due_at: null, counts_toward_total: true },
    { key: "owner_self_approvals", capability: "audit.read", group: "work", filter: { owner_self_approved: "true", from: "2026-10-01" }, available: true, count: 1, oldest_at: "2026-10-05T02:00:00Z", earliest_due: null, days: null, band: "watch", severity: "none", late: null, due_today: null, due_at: null, counts_toward_total: false },
    { key: "holiday_events_to_approve", capability: "season.approve", group: "approve", filter: { approvable: "me" }, available: true, count: 0, oldest_at: null, earliest_due: null, days: null, band: "decide", severity: "none", late: null, due_today: null, due_at: null, counts_toward_total: true },
  ],
};

// AA-1190: the price setup progress card (trip plans per next step of the workbench).
const PRICE_SETUP: PriceSetupProgress = {
  steps: ["not_served", "add_components", "fix_inactive", "load_rates", "approve_fx", "approve_rule", "recompute", "make_sellable", "done"],
  by_next_step: { not_served: 3, add_components: 12, fix_inactive: 0, load_rates: 7, approve_fx: 0, approve_rule: 0, recompute: 4, make_sellable: 2, done: 30 },
  total: 58,
  served_total: 55, // AA-1318: total - not_served
  degraded: false,
  generated_at: "2026-10-23T01:55:00Z",
};

// AA-1159: stop-sales waiting for a second person (invented suppliers, hotels and dates).
// AA-1151: add-on offers (invented activities) and the contracts ending soon.
function addonOffer(i: number): AddonOffer {
  const status = (["draft", "published", "retired"] as const)[i % 3];
  return {
    id: `a1151000-0000-4000-8000-00000000000${i}`,
    component_id: `sv:9100000${i}-0000-4000-8000-000000000000`,
    service_id: `9100000${i}-0000-4000-8000-000000000000`,
    service_code: `SVC-00010${i}`,
    service_title: ["Lotus lake paddle", "Lantern night walk", "Herb garden cooking class with a very long title"][i % 3],
    service_type: "activity",
    unit: "person",
    supplier_code: `SUP-00000${i + 1}`,
    supplier_name: ["Lotus Bay Travel", "Mekong Riverside Co.", "Highland Trails Ltd"][i % 3],
    status,
    min_pax: 2,
    cutoff_hours: 24,
    operating_weekdays: i % 2 ? [1, 2, 3, 4, 5, 6, 7] : [1, 4],
    start_times: i % 2 ? [] : ["08:30", "14:00"],
    child_pct: i === 0 ? "50.00" : null,
    sort_order: 0,
    featured: false,
    writers: i === 0 ? ["u-layout"] : ["u-002"],
    published_by: status === "published" ? "u-003" : null,
    published_at: status === "published" ? "2026-11-02T04:00:00Z" : null,
    owner_self_approved: false,
    updated_at: `2026-11-0${i + 1}T04:00:00Z`,
    places: [{ destination_id: `d000000${i}-0000-4000-8000-000000000000`, role: "operates", name: ["Hanoi", "Hoi An", "Luang Prabang"][i % 3], country: "Vietnam" }],
    missing: status === "draft" && i > 2 ? ["no_price"] : [],
    content_published: true,
  };
}
const EXPIRING: ExpiringContract[] = [
  { id: "c1151000-0000-4000-8000-000000000001", title: "2026 excursions", reference: null, supplier_id: "51151000-0000-4000-8000-000000000001", supplier_code: "SUP-000001", supplier_name: "Lotus Bay Travel", supplier_categories: ["activity"], valid_to: "2026-12-31", days_left: 38, announced: true, mailed: true },
  // AA-1177: a hotel contract with a long name (worst case for the row), announced but not e-mailed yet.
  { id: "c1177000-0000-4000-8000-000000000002", title: "Riverside Garden Resort and Spa rooms 2026 (all room types, all boards)", reference: "RGR-2026-A", supplier_id: "51177000-0000-4000-8000-000000000002", supplier_code: "SUP-000002", supplier_name: "Mekong Riverside Co.", supplier_categories: ["hotel", "dmc"], valid_to: "2027-01-15", days_left: 53, announced: true, mailed: false },
];

// AA-1486: published contracts without cancellation tiers (invented): a stated reason of a long length, one published
// before a reason was asked, and more than the section shows at first.
function withoutTiers(i: number): ContractWithoutTiers {
  return {
    id: `c1486000-0000-4000-8000-00000000000${i}`,
    title: i === 0 ? "Riverside Garden Resort and Spa rooms 2026 (all room types, all boards)" : `2026 excursions ${i}`,
    reference: null,
    valid_from: "2026-01-01",
    valid_to: i === 1 ? null : "2027-03-31",
    published_at: NOW,
    supplier_id: `51486000-0000-4000-8000-00000000000${i}`,
    supplier_code: `SUP-00000${i + 1}`,
    supplier_name: ["Mekong Riverside Co.", "Lotus Bay Travel", "Highland Trails Ltd"][i % 3],
    reason: i === 0 ? "The supplier sends its cancellation terms with the next season's sheet; until then it charges case by case." : i === 1 ? null : "Entrance tickets only",
  };
}

function stopSale(i: number): StopSale {
  const end = i % 3 === 2;
  return {
    id: `5500000${i}-0000-4000-8000-000000000000`,
    contract_id: `c000000${i}-0000-4000-8000-000000000000`,
    contract_title: `Contract ${2027 + (i % 2)} rates`,
    contract_status: "published",
    supplier_id: `5000000${i}-0000-4000-8000-000000000000`,
    supplier_code: `SUP-00000${i + 1}`,
    supplier_name: ["Lotus Bay Travel", "Mekong Riverside Co.", "Highland Trails Ltd"][i % 3],
    component_id: i % 2 ? `sv:9000000${i}-0000-4000-8000-000000000000` : `rt:8000000${i}-0000-4000-8000-000000000000`,
    hotel_code: i % 2 ? null : `HTL-00000${i + 1}`,
    hotel_name: i % 2 ? null : "Bamboo Garden Hotel",
    room_type_name: i % 2 ? null : "Deluxe Twin",
    service_code: i % 2 ? `SVC-00000${i + 1}` : null,
    service_title: i % 2 ? "Sunset river cruise" : null,
    date_from: `2026-12-0${i + 1}`,
    date_to: `2026-12-1${i + 1}`,
    note: "Supplier e-mail: closed for a private event",
    status: end ? "approved" : "pending",
    created_by: i === 0 ? "u-layout" : "u-002",
    created_by_name: i === 0 ? "Layout Admin" : "Mai Tran",
    created_at: `2026-10-2${i}T04:00:00Z`,
    end_requested_by: end ? "u-003" : null,
    end_requested_by_name: end ? "Quang Le" : null,
    end_requested_at: end ? "2026-10-22T08:00:00Z" : null,
    end_reason: end ? "The supplier reopened the dates" : null,
  };
}

/** AA-1389 / AA-1390: GET /booking/workqueue-settings (Settings > General, administrators). */
export const WORKQUEUE_SETTINGS = {
  serve_enabled: true, serve_per_minute: 60, serve_per_client_per_minute: 600, relay_enabled: true, relay_fresh_s: 60,
  relay_stale_max_s: 900, relay_timeout_ms: 2000, relay_max_parallel: 8, configured: true, updated_at: CLOCK,
  bounds: {
    serve_per_minute: [1, 120], serve_per_client_per_minute: [10, 3000], relay_fresh_s: [10, 300],
    relay_stale_max_s: [0, 900], relay_timeout_ms: [500, 3000], relay_max_parallel: [1, 32],
  },
};

export function answer(method: string, path: string, query: URLSearchParams): FixtureAnswer | null {
  if (method !== "GET") return null;
  const seg = path.split("/").filter(Boolean);
  const at = (i: number) => seg[i];
  const p = seg.join("/");

  if (p === "staff/me") return ok(STAFF_ME);
  if (p === "staff/me/preferences") return ok({ notify: {} });
  if (p === "staff/me/self-approval") return ok({ is_business_owner: false, approve: false, payout: false }); // AA-1158
  if (p === "staff/directory") return ok({ items: range(8).map((i) => ({ cis_user_id: `u-${pad(i, 3)}`, name: staffProfile(i).name, role: ROLES[i % 4] })) });
  if (p === "staff") return ok({ items: range(query.get("active") === "false" ? 3 : 18).map(staffProfile) });
  if (at(0) === "staff" && seg.length === 2) return ok(staffDetail(at(1)));

  if (p === "notifications") return ok(NOTIFICATIONS);
  // AA-1219: the currency pickers' source, as the platform runs today (USD only enabled)
  if (p === "currencies") return ok({ enabled: ["USD"], base: "USD", selling: ["USD", "AUD", "EUR", "GBP", "SGD"], quote: ["USD", "AUD", "EUR", "GBP", "SGD", "VND"] });
  if (p === "countries") return ok({ items: [{ iso2: "VN", name: "Vietnam" }, { iso2: "KH", name: "Cambodia" }, { iso2: "LA", name: "Laos" }, { iso2: "TH", name: "Thailand" }] });
  if (p === "audit-logs") return ok(auditLogs());
  if (p === "staff-roles") return ok(staffRoles());
  if (p === "workqueue-settings") return ok(WORKQUEUE_SETTINGS);
  if (p === "role-tabs") return ok(ROLE_TABS); // AA-1432

  if (p === "trip-cases/summary") return ok(TRIP_CASE_SUMMARY);
  if (p === "trip-cases") {
    const limit = Number(query.get("limit") || ROWS);
    return ok(page(range(Math.min(limit, ROWS)).map(tripCase), 214));
  }
  if (p === "trip-cases/close-queue") return ok(closeQueue(query)); // before the case detail: "close-queue" is no code
  if (at(0) === "trip-cases" && seg.length === 2) return ok(tripCaseDetail(at(1)));
  if (at(0) === "trip-cases" && at(2) === "activity") return ok({ items: [], next_before: null });

  if (p === "versions") return ok(page(range(ROWS).map(versionListItem), 96));


  if (p === "suppliers") return ok(page(range(ROWS).map(supplier), 132) satisfies SupplierList);
  // AA-1158 part 2 (review S289): the admin-edited choices of the supplier profile (form selects, profile labels).
  if (p === "supplier-profile-options") {
    const opt = (kind: string, code: string, label: string, position: number) => ({
      id: `5d000000-0000-4000-8000-${pad(position, 12)}`, kind, code, label_en: label, label_vi: label, position,
      active: true, updated_at: null, updated_by: null,
    });
    return ok({
      kinds: {
        contact_role: [opt("contact_role", "reservations", "Reservations", 10), opt("contact_role", "accounts", "Accounts", 20)],
        terms_basis: [opt("terms_basis", "deposit_balance", "Deposit, then the balance", 20)],
        terms_method: [opt("terms_method", "bank_transfer", "Bank transfer", 10)],
      },
    });
  }
  if (p === "suppliers/summary") return ok({ total: 132, active: 118, inactive: 14, countries: 6, contracts_ending_30d: 4 } satisfies SupplierSummary);
  if (at(0) === "suppliers" && at(2) === "contracts") return ok({ items: CONTRACTS });
  if (at(0) === "suppliers" && seg.length === 2) {
    // AA-1324: the readiness strip's worst case (the contract ends inside the expiring window, a bank account waits,
    // bookings to send) and more activity rows than the card shows (it keeps 5).
    const s: SupplierDetail = {
      ...supplier(1),
      code: at(1),
      contract_counts: { total: 5, drafts: 1, in_force: 1 },
      recent_activity: [...ACTIVITY, ...ACTIVITY.map((x) => ({ ...x, id: `${x.id}-older` }))],
      readiness: { rates_in_force: 12, covered_until: "2026-12-31", covered_open: false, bookings_to_send: 3, bank: { approved: false, pending: true } },
    };
    return ok(s);
  }
  if (at(0) === "contracts" && at(2) === "rates") return ok({ items: [...range(8).map((i) => rate(i, false)), ...range(4).map((i) => rate(i, true))] });

  // AA-835: supplier photos (no preview URL: no network in the check) and the CIS content panel, long text.
  if ((at(0) === "hotels" || at(0) === "services") && at(2) === "media") {
    return ok({ items: range(3).map((i) => supplyMedia(i, at(0) === "hotels" ? "hotel" : "service")), max_bytes: 3145728, max_active: 40 } satisfies MediaList);
  }
  if (p === "hotels") return ok(page(range(ROWS).map(hotel), 86));
  if (at(0) === "hotels" && at(2) === "rates") return ok({ items: range(10).map((i) => rate(i, false)) });
  if (at(0) === "hotels" && seg.length === 2) {
    const h: HotelDetail = { ...hotel(0), room_types: range(4).map(roomType), recent_activity: ACTIVITY, content: CIS_CONTENT };
    return ok(h);
  }

  if (p === "services") return ok(page(range(ROWS).map(service), 203));
  if (at(0) === "services" && at(2) === "rates") return ok({ items: range(8).map((i) => rate(i, true)) });
  if (at(0) === "services" && seg.length === 2) {
    const s: ServiceDetail = { ...service(0), recent_activity: ACTIVITY, content: { ...CIS_CONTENT, content_status: "stale", description: null, highlights: [] } };
    return ok(s);
  }

  if (p === "pricing/rules") return ok(RULES);
  if (p === "pricing/fx-rates") return ok(FX);
  if (p === "pricing/cancellation-policies") return ok(CANCELLATION_POLICIES);
  if (p === "pricing/partner-tiers") return ok(AGENCY_TIERS);
  if (p === "pricing/partner-tier-discounts") return ok(TIER_DISCOUNTS);
  if (p === "pricing/partner-terms") return ok({ today: "2026-10-23", items: range(ROWS).map(partnerTerms) });
  if (p === "pricing/partner-rate-cards") return ok(RATE_CARDS);
  if (p.startsWith("pricing/partner-tariffs/")) return ok(TARIFF);
  if (p.startsWith("pricing/tour-dmcs/") && seg.length === 3) return ok(tourDmcs(at(2)));
  if (p.startsWith("pricing/tour-hotels/") && seg.length === 3) return ok(tourHotels(at(2)));
  if (p === "pricing/tour-dmc-suggestions") return ok(DMC_SUGGESTIONS);
  if (p === "pricing/partner-assortment") return ok({ items: ASSORTMENT_RULES });
  if (p.startsWith("pricing/partner-assortment/") && p.endsWith("/preview")) return ok(ASSORTMENT_PREVIEW);
  if (p === "catalog/price-readiness") return ok(READINESS);
  if (p === "catalog/price-workbench") return ok(WORKBENCH);
  if (p === "pricing/policy") return ok(POLICY);
  if (p === "pricing/season-calendars") return ok(SEASON_CALENDARS);
  if (p === "pricing/season-timeline") return ok(seasonTimeline(Number(query.get("year"))));
  if (p === "pricing/holiday-events") return ok(HOLIDAY_EVENTS);
  if (at(0) === "catalog" && at(1) === "trip-plans" && at(3) === "price-versions") return ok(PRICE_VERSIONS);
  if (at(0) === "catalog" && at(1) === "trip-plans" && at(3) === "season-calendar") return ok(PLAN_CALENDAR);
  // AA-1190 / AA-1394: the pending versions; `approvable=me` leaves the viewer's own out
  if (p === "catalog/price-versions") return ok({ items: PRICE_VERSIONS.items.filter((v) => v.status === "pending" && (query.get("approvable") !== "me" || v.created_by.id !== STAFF_ME.cis_user_id)) });
  // AA-1446: published versions ending within the reminder steps (Pricing > Workbench, "Ending soon").
  if (p === "catalog/price-versions/ending") return ok({ steps: [60, 30, 7], today: "2026-10-20", items: [] });
  if (at(0) === "catalog" && at(1) === "price-versions" && at(3) === "withdraw-preview") return ok(WITHDRAW_PREVIEW);
  if (at(0) === "catalog" && at(1) === "price-versions" && seg.length === 3) {
    const v = PRICE_VERSIONS.items.find((x) => x.id === at(2));
    if (v) return ok(versionDetail(v));
  }

  if (p === "b2b-desk/summary") return ok(DESK_SUMMARY);
  if (p === "b2b-desk/inbox") return ok(DESK_INBOX);
  if (p === "b2b-desk/quotes" || p === "b2b-desk/holds") return ok(funnelPage(p === "b2b-desk/quotes" ? "quotes" : "holds", query));
  if (p === "b2b-desk/on-request") {
    const state = (query.get("state") || "open") as OnRequestPage["state"];
    return ok({ ...page(range(ROWS).map(onRequestLine), 63), state } satisfies OnRequestPage);
  }
  if (p === "b2b-desk/departures") return ok(deskDepartures());
  // AA-1073 rest (bk-048): the departure board and one departure's drawer.
  if (p === "b2b-desk/departure-board") return ok(boardPage(query));
  if (at(0) === "b2b-desk" && at(1) === "departure-board" && seg.length === 3) return ok(boardDetail(at(2)));
  if (at(0) === "b2b-desk" && at(1) === "departures" && at(3) === "incidents") return ok({ items: [] });
  // AA-1075 (bk-047): the manifest, the staff-entered bookings and the after-sale panel of an agency booking.
  if (at(0) === "b2b-desk" && at(1) === "departures" && at(3) === "manifest") return ok(manifest(at(2)));
  if (p === "b2b-desk/entries") return ok({ ...page(range(ROWS).map(deskEntry), 12), awaiting_approval: 2 });
  if (p === "b2b-desk/agencies") return ok({ items: range(3).map((i) => ({ partner_id: uuid("a", i), tenant_id: uuid("t", i), agency_name: `Lanternfield Travel ${i + 1}`, billing_currency: "USD", tier_code: "standard" })) });
  if (at(0) === "b2b-desk" && at(1) === "bookings" && at(3) === "cancellation") return ok({ cancellation: null });
  if (at(0) === "b2b-desk" && at(1) === "bookings" && at(3) === "reductions") return ok({ items: [] });
  if (at(0) === "tour-terms") return ok({ items: [] });

  if (p === "catalog/geo/destinations") return ok(destinationPage());
  if (at(0) === "catalog" && at(1) === "geo" && at(2) === "destinations" && seg.length === 4) return ok(destinationDetail(at(3)));
  if (p === "catalog/geo/countries") return ok(COUNTRY_LIST);
  if (at(0) === "catalog" && at(1) === "geo" && at(2) === "countries" && seg.length === 4) return ok(countryDetail(at(3)));

  if (p === "trip-checks/readiness") {
    return ok({ items: range(ROWS).map(tripReadiness), total: 41, limit: ROWS, offset: 0, counts: { attention: 29, ready: 12, all: 41 } } satisfies TripReadinessPage);
  }
  if (p === "trip-checks") return ok({ items: range(ROWS).map(tripCheck), total: 73, limit: ROWS, offset: 0 } satisfies TripCheckPage);
  if (p === "case-lifecycle/runs") return ok({ items: LIFECYCLE_RUNS, scheduled_mode: "live", schedule_utc_hour: 1 });
  // AA-1390: this person has nothing in CIS; aa1390-today-peers.spec.ts answers every other state
  if (p === "today/peers") return ok({ peers: ["cis", "partner"].map((app) => ({ app, state: "none", checked_at: null, age_s: null, queues: [] })) });
  if (p === "today/owner") return ok(query.get("preview") === "true" ? OWNER_TODAY : OWNER_NONE); // AA-1394
  if (p === "my-work/summary") return ok(query.get("preview") === "true" ? { ...MY_WORK, viewer: "preview" } : MY_WORK);
  if (p === "my-work/price-setup") return ok(PRICE_SETUP);
  if (p === "supply/restrictions" && query.get("kind") === "stop_sale") {
    const items = range(3).map(stopSale).filter((s) => query.get("review") !== "me" || s.created_by !== "u-layout");
    return ok({ items, total: items.length } satisfies StopSalePage);
  }
  // The supplier Rates tab's inventory terms (allotment, free sale, on request) of a contract: none in the fixture.
  if (p === "supply/restrictions") return ok({ items: [], total: 0 } satisfies StopSalePage);
  if (p === "add-ons") {
    const items = range(4).map(addonOffer).filter((o) => query.get("approvable") !== "me" || (o.status === "draft" && !o.writers.includes("u-layout")));
    return ok({ items, total: items.length } satisfies AddonPage);
  }
  if (p === "contracts/without-cancellation-tiers") {
    return ok({ items: range(query.get("supplier") ? 1 : 10).map(withoutTiers) } satisfies { items: ContractWithoutTiers[] });
  }
  if (p === "contracts/expiring") return ok({ window_days: 60, items: EXPIRING });
  if (p === "supplier-bookings/summary") return ok({ requested: ANSWERS_PENDING, overdue: 2, pending: 3, answer_days: 3 } satisfies SupplierBookingSummary);
  if (p === "supplier-bookings" && query.get("status") === "requested" && query.get("open_case") === "true") {
    const offset = Number(query.get("offset") || 0), limit = Number(query.get("limit") || 50);
    const items = range(ANSWERS_PENDING).map(requestedBooking).slice(offset, offset + limit);
    return ok({ items, total: ANSWERS_PENDING, limit, offset } satisfies SupplierBookingPage);
  }
  if (p === "supplier-bills/summary") return ok(SUPPLIER_BILLS_SUMMARY);
  if (p === "supplier-bills") return ok(billingPage(range(ROWS).map(supplierBill), 24));
  const finance = financeAnswer(p, seg);
  if (finance) return finance;

  // AA-1037: Agency billing (the four tabs) and an agency invoice; `tenant_id` filters like the API (the CIS deep link).
  if (p === "agency-invoices/summary") return ok(AB_SUMMARY);
  if (p === "agency-invoices") {
    const tenant = query.get("tenant_id");
    const kind = query.get("kind"), status = query.get("status") || "all";
    // AA-1321: like the API, `counts` honours the agency and the kind, never the status.
    const rows = range(47).map(agencyInvoice).filter((r) => (!tenant || r.party_tenant_id === tenant) && (!kind || r.invoice_kind === kind));
    const of = (s: string) => rows.filter((r) =>
      s === "all" || (s === "overdue" ? r.overdue_days > 0 : s === "waiting" ? Number(r.waiting) > 0 : r.status === s));
    const counts: InvoiceCounts = {
      all: of("all").length, draft: of("draft").length, issued: of("issued").length, overdue: of("overdue").length,
      waiting: of("waiting").length, paid: of("paid").length, void: of("void").length,
    };
    const offset = Number(query.get("offset") || 0), limit = Number(query.get("limit") || 25);
    return ok({ items: of(status).slice(offset, offset + limit), total: of(status).length, counts } satisfies InvoicePage);
  }
  if (at(0) === "agency-invoices" && seg.length === 2) return ok(agencyInvoiceDetail(at(1)));
  if (p === "agency-payments") {
    const state = query.get("state") || "recorded";
    const rows = range(ROWS * 3).map(agencyPayment).filter((r) => state === "all" || r.status === state);
    return ok({ items: rows.slice(0, ROWS), total: state === "all" ? 38 : 13 } satisfies AgencyBillingPage<AgencyPayment>);
  }
  if (p === "agency-billing/status") return ok({ items: AB_STATUS_ROWS });
  if (p === "agency-billing/runs") return ok({ items: AB_RUNS });
  if (p === "billing-entities") return ok({ items: AB_ENTITIES });
  if (p === "tax-rules") return ok({ items: AB_TAX_RULES });
  if (p === "billing-terms") return ok({ items: AB_TERMS });
  if (p === "partner-terms-clauses") return ok({ items: AB_CLAUSES });

  if (p === "catalog/trip-plans/facets") return ok(TRIP_PLAN_FACETS);
  if (at(0) === "catalog" && at(1) === "trip-plans" && at(3) === "prices") return ok({ ...PRICE_MATRIX, source_id: at(2) });
  if (at(0) === "catalog" && at(1) === "trip-plans" && at(3) === "components") return ok(planComponents(at(2)));
  if (at(0) === "catalog" && at(1) === "trip-plans" && at(3) === "component-suggestions") return ok(suggestions(at(2)));
  if (p === "supply/options") {
    const kind = query.get("kind");
    const q = (query.get("q") ?? "").toLowerCase();
    return ok({ items: SUPPLY_OPTIONS.filter((o) => (!kind || o.kind === kind) && (!q || `${o.code} ${o.label}`.toLowerCase().includes(q))) });
  }
  if (at(0) === "catalog" && at(1) === "trip-plans" && at(3) === "operability") return ok(operability(at(2)));
  if (at(0) === "catalog" && at(1) === "trip-plans" && at(3) === "departures" && seg.length === 4) return ok(planDepartures(at(2)));
  if (at(0) === "catalog" && at(1) === "departures" && at(3) === "allotments") return ok(departureAllotments(at(2)));
  if (at(0) === "catalog" && at(1) === "trip-plans" && seg.length === 3 && at(2) === CHOICES_PLAN) {
    const d = tripPlanDetail(at(2));
    return ok({ ...d, supplier: { id: uuid("d", 1457), code: "SUP-001457", company_name: "Invented Saltmarsh Expeditions", status: "pending" } });
  }
  if (at(0) === "catalog" && at(1) === "trip-plans" && seg.length === 3) return ok(tripPlanDetail(at(2)));
  if (p === "catalog/trip-plans") {
    if (query.get("orphaned") === "true") return ok(page(range(9).map(orphanedPlan), 9));
    return ok(page(range(ROWS).map(tripPlan), 412));
  }

  return null;
}

// AA-1394: the B2B desk "Quotes" / "Holds" tabs. The funnel's own period with test data on answers the funnel's number
// as the list total (what the API guarantees with one count query); any other query answers another total, so a link
// built with the wrong period or without `test=1` shows a total that differs from the tile.
const FUNNEL_AGENCIES = ["Lanternfield Travel 1", "Harbourlight Tours", "Quietcove Agency"];
function funnelPage(what: "quotes" | "holds", query: URLSearchParams): FunnelPage<FunnelQuote> | FunnelPage<FunnelHold> {
  const f = OWNER_TODAY.funnel!;
  const same = query.get("from") === f.from && query.get("to") === f.to && query.get("include_test") === "true";
  const total = same ? (what === "quotes" ? f.quotes! : f.holds!) : 5;
  const n = Math.min(total, Number(query.get("limit")) || ROWS);
  const base = (i: number) => ({
    id: uuid("f", i), created_at: `2026-10-${pad((i % 28) + 1, 2)}T09:30:00+00:00`, agency_name: FUNNEL_AGENCIES[i % 3]!,
    proposal_ref: `PR-2026-${pad(400 + i, 4)}`, proposal_version: 1 + (i % 2), test_data: i % 5 === 4,
  });
  const meta = { from: query.get("from"), to: query.get("to"), total, limit: Number(query.get("limit")) || ROWS, offset: 0 };
  if (what === "quotes") {
    return { ...meta, items: range(n).map((i): FunnelQuote => ({ ...base(i), currency: i % 3 ? "USD" : "EUR", total_b2b_price: `${1200 + i * 35}.00`,
      valid_until: `2026-10-${pad((i % 28) + 1, 2)}T21:30:00+00:00`, partner_tier_code: i % 2 ? "standard" : null, held: i % 3 === 0 })) };
  }
  const states: FunnelHold["status"][] = ["active", "confirmed", "expired", "released"];
  return { ...meta, items: range(n).map((i): FunnelHold => ({ ...base(i), status: states[i % 4]!, expires_at: `2026-10-${pad((i % 28) + 1, 2)}T21:30:00+00:00`,
    confirmed_at: i % 4 === 1 ? NOW : null, case_code: i % 4 === 1 ? `TC-2026-${pad(300 + i, 4)}` : null })) };
}

