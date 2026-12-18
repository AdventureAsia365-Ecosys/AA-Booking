// lib/api/types.ts
// AA-683 — response shapes of the Booking API as built on feat/aa-681-staff-auth-trip-case-versions
// (bk-003 + bk-005; backend app/routers/*, app/trip_cases/*, app/customers/*). The backend returns plain
// dicts, so these types are read off the SQL column lists; keep them in step with those files.
// Dates and timestamps arrive as ISO strings; money as decimal strings (never floats).

import type { StaffRole } from "../rbac";

export type IsoDate = string; // "2026-10-14"
export type IsoDateTime = string; // "2026-10-14T09:15:00+00:00"
export type DecimalString = string; // "1234.50"

/** Offset pages: trip cases, versions, customers. */
export interface OffsetPage<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

/** Keyset pages: activity, notifications, audit log. Pass `next_before` as `before`. */
export interface CursorPage<T> {
  items: T[];
  next_before: string | null;
}

// ── Staff ────────────────────────────────────────────────────────────────────
export interface StaffProfile {
  cis_user_id: string;
  email: string | null;
  name: string | null;
  /** A built-in role (`StaffRole`) or, for a booking-custom holder, its custom role code (AA-1155, `custom_*`). */
  role: StaffRole | CustomRoleCode;
  /** AA-1155: the custom role's label (a booking-custom holder); null or absent for a built-in role. */
  role_label?: string | null;
  active: boolean;
  cis_role: string | null;
  created_at: IsoDateTime | null;
  last_seen_at: IsoDateTime | null;
  /** AA-680: linked to a company sign-in (Cognito); the role follows the booking-* group, set in CIS → Platform → Staff. */
  managed_in_directory?: boolean;
}

/** AA-1155: a custom role's code (bk-062 `^custom_[a-z][a-z0-9_]{1,46}$`). */
export type CustomRoleCode = `custom_${string}`;

export interface StaffMe extends StaffProfile {
  /** The capabilities the API grants this session: the pages follow them (lib/rbac.ts canSeePage, AA-1155 T7). */
  permissions: string[];
  /** AA-911 D-1: this session came from the Preview-only client and is read-only (permissions already capped). */
  preview_viewer?: boolean;
  /** AA-1157: the owner's read-only "view as a lower role" (role and permissions are the view's), else null. */
  view_as?: StaffViewAs | null;
  /** AA-1157: every write is refused (a view, or a Preview session). */
  read_only?: boolean;
  /** AA-1432: the staff admin tabs this role sees (lib/rbac.ts TAB_IDS), set by an administrator; null = every tab its
   *  capabilities open (admin, a role not narrowed). */
  tabs?: string[] | null;
}

/** The page's view of the owner's view (never the session id: only the BFF holds it, in an httpOnly cookie). */
export interface StaffViewAs {
  target_role: string;
  target_label: string;
  viewer_role: string;
  expires_at: IsoDateTime;
}

export interface StaffDirectoryEntry {
  cis_user_id: string;
  name: string | null;
  role: StaffRole | CustomRoleCode;
  /** AA-1155: a custom role's label (null for a built-in role). */
  role_label?: string | null;
}

export interface StaffAssignmentRow {
  role: string;
  assigned_at: IsoDateTime;
  trip_case_id: string;
  code: string;
  status: TripCaseStatus;
  start_date: IsoDate | null;
  /** AA-1046: replaces the customer name (the B2C customer table is retired). */
  channel: TripCaseChannel;
}

export interface StaffDetail extends StaffProfile {
  updated_at: IsoDateTime | null;
  open_assignments: StaffAssignmentRow[];
  counts: { open_assignments: number; assignments: number };
}

export interface StaffPreferences {
  notify: Record<string, boolean>;
}

// ── Trip cases ───────────────────────────────────────────────────────────────
export const TRIP_CASE_STATUSES = [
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
  "completed",
  "cancelled",
] as const;
export type TripCaseStatus = (typeof TRIP_CASE_STATUSES)[number];

/** "crm": a B2B case opened by AA-Partner through booking.b2b.v1 (bk-020, AA-973). */
export type SourceSystem = "tripplanner" | "manual" | "cis" | "crm";

/** b2c: a direct customer; b2b: an agency booking from the partner API (no customer row, party_tenant_id set). */
export type TripCaseChannel = "b2c" | "b2b";

export interface CaseAssignee {
  cis_user_id: string;
  role: string;
  name: string | null;
  assigned_at: IsoDateTime;
}

export interface TripShape {
  trip_title: string | null; // null = custom trip
  leg_titles: string[];
  leg_count: number;
  duration_days: number | null;
  trip_end_date: IsoDate | null;
}

export interface TripCaseListItem extends TripShape {
  id: string;
  code: string;
  status: TripCaseStatus;
  /** AA-1046: no customer link any more (the B2C half is retired; a b2c case is read-only history). */
  channel: TripCaseChannel;
  /** The agency (AA-Partner tenant id) of a B2B case; null on B2C. */
  party_tenant_id: string | null;
  /** AA-1128: the agency's name from booking.b2b_partners (null on B2C or when Booking has no partner row). */
  party_agency_name?: string | null;
  trip_style: string | null;
  start_date: IsoDate | null;
  end_date: IsoDate | null;
  pax: number | null;
  pax_adults: number | null;
  pax_children: number | null;
  currency: string | null;
  notes: string | null;
  source_system: SourceSystem;
  source_id: string | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
  assignees: CaseAssignee[];
  countries: string[];
  latest_version: number | null;
}

export interface TripCaseSummary {
  open: number;
  new_inquiry: number;
  mine: number;
  proposals_awaiting: number;
  by_status: Record<TripCaseStatus, number>;
  mom_delta: { created_this_month: number; created_last_month: number; delta: number };
}

/** AA-986 L5 (root ADR 0015) — the served state of a CIS catalog key, read live by the backend. */
export type CatalogState = "served" | "retired" | "paused" | "not_in_catalog";

export interface CatalogKeyState {
  source_system: "cis";
  source_id: string;
  state: CatalogState;
  reason: string | null;
  changed_at: IsoDateTime | null;
}

/** A key the case uses that is retired or no longer in the catalog, and where the case uses it. */
export interface TourAlert extends CatalogKeyState {
  used_by: ("leg" | "case" | "item")[];
}

export interface TripCaseLeg {
  position: number;
  source_tour_id: string;
  day_from: number;
  day_to: number;
  source_system?: string | null;
  source_id?: string | null;
  /** null when the leg has no catalog key or the catalog could not be read. */
  catalog?: CatalogKeyState | null;
}

export type VersionBadge = "draft" | "sent" | "approved" | "superseded";

export interface Version {
  id: string;
  version_number: number;
  title: string | null;
  notes: string | null;
  total_price: DecimalString | null;
  currency: string | null;
  channel: string | null;
  valid_until: IsoDate | null;
  fx_locked: { rate: DecimalString; as_of: IsoDateTime | null } | null;
  is_sent_to_customer: boolean;
  sent_at: IsoDateTime | null;
  sent_by: string | null;
  is_approved: boolean;
  approved_at: IsoDateTime | null;
  approved_by: string | null;
  approval_note: string | null;
  created_by: string | null;
  created_at: IsoDateTime;
  updated_by: string | null;
  updated_at: IsoDateTime;
  badge: VersionBadge;
}

export interface CaseVersion extends Version {
  item_count: number;
}

export interface StatusHistoryRow {
  from_status: TripCaseStatus | null;
  to_status: TripCaseStatus;
  changed_by: string | null;
  note: string | null;
  changed_at: IsoDateTime;
}

export interface AssignmentRow {
  id: string;
  staff_user_id: string;
  staff_name: string | null;
  role: string;
  assigned_by: string | null;
  assigned_at: IsoDateTime;
  unassigned_at: IsoDateTime | null;
}

export interface TripCaseDetail extends Omit<TripCaseListItem, "latest_version"> {
  inquiry_snapshot: Record<string, unknown> | null;
  inbox_event_id: string | null;
  legs: TripCaseLeg[];
  versions: CaseVersion[];
  status_history: StatusHistoryRow[];
  assignments: AssignmentRow[];
  allowed_transitions: TripCaseStatus[];
  /** AA-682 S1 (bk-026): the supply track; state `booked` = the "Confirmed & Booked" badge. */
  supply?: import("./supplierBookings").SupplyState;
  /** AA-986 L5: tours this case uses that AA no longer serves (kept; staff decide what to do). */
  tour_alerts?: TourAlert[];
  /** AA-996: ISO-2 countries the legs go through (CIS tour countries, then the inquiry's route-day places); shown
   *  when staff have not set `countries`. Optional: an API before AA-996 does not send it. */
  leg_countries?: string[];
}

export interface ActivityItem {
  id: string;
  kind: "status" | "audit";
  at: IsoDateTime;
  actor: { id: string | null; name: string | null };
  action: string;
  entity_label: string | null;
  summary: string | null;
  before: unknown;
  after: unknown;
}

/** One supplier net cost line of a version item (bk-004 version_item_costs, entry order). */
export interface VersionItemCost {
  id: string;
  net_amount: DecimalString;
  net_currency: string;
  supplier_note: string | null;
  /** The published supplier rate the line was defaulted from (bk-010, AA-823); provenance only. */
  supplier_rate_id?: string | null;
}

/** The hotel room type or service a version item books (bk-010, AA-823). */
export interface VersionItemSupply {
  kind: "room_type" | "service";
  id: string;
  code: string;
  label: string;
  active: boolean;
  /** AA-835: the hotel (of a room type) or the service whose CIS content the item carries. */
  entity_type?: "hotel" | "service";
  entity_id?: string;
  /** AA-835: the description / highlights CIS **published** for it; null / [] otherwise (draft, stale, none). */
  description?: string | null;
  highlights?: string[];
  /** AA-1040: the AI mark of that published text (null when none, or before CIS serves it). */
  ai?: import("@/ui/booking/aiMark").AiMark | null;
}

/** AA-1013: what the CIS catalog says today about the tour (and day) a version item was made from. Read live on every
 *  items response; never stored. `day_number` / `title` only for a tour copied day by day (one-day items). */
export interface VersionItemCis {
  source_id: string;
  tour_title: string | null;
  tour_updated_at: string | null;
  day_number: number | null;
  /** Today's CIS title of that day; null when the item is not a day copy (a leg, a B2B line) or CIS has no title. */
  title: string | null;
  /** The stored title differs from `title` (whitespace aside). */
  changed: boolean;
}

export interface VersionItem {
  id: string;
  position: number;
  title: string;
  day_from: number;
  day_to: number;
  source_tour_id: string | null;
  notes: string | null;
  /** Absent on an API without the pricing branch (bk-004 / AA-810). */
  costs?: VersionItemCost[];
  hotel_room_type_id?: string | null;
  service_id?: string | null;
  supply?: VersionItemSupply | null;
  /** AA-1013: null when the item has no catalog tour or the catalog could not be read. */
  cis?: VersionItemCis | null;
}

export interface VersionWithItems extends Version {
  items: VersionItem[];
}

/** A row of the cross-case list GET /booking/versions. */
export interface VersionListItem extends Omit<Version, "updated_by"> {
  trip_case_id: string;
  trip_case_code: string;
  trip_case_status: TripCaseStatus;
  /** AA-1037: the case's channel (the version's own `channel` is its pricing channel). */
  trip_case_channel: TripCaseChannel;
  start_date: IsoDate | null;
  end_date: IsoDate | null;
  sales_id: string | null;
  /** In this list `updated_by` is an object (versions.list_versions), not the bare CIS user id. */
  updated_by: { id: string | null; name: string | null };
  leg_titles: string[];
  trip_title: string | null;
  duration_days: number | null;
}

// ── Customers ────────────────────────────────────────────────────────────────
export type CustomerStatus = "lead" | "active" | "past" | "blocked";
export type CustomerSource = "manual" | "otp" | "tripplanner_lead";

export interface CustomerSummary {
  id: string;
  code: string | null;
  name: string | null;
  email: string | null;
  phone: string | null;
  address: string | null;
  verified: boolean;
  is_blocked: boolean;
  needs_merge_review: boolean;
  merge_candidate_id: string | null;
  source: CustomerSource | null;
  contact_consent: boolean;
  contact_consent_at: IsoDateTime | null;
  case_count: number;
  open_case_count: number;
  last_activity_at: IsoDateTime | null;
  status: CustomerStatus;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface CustomerDetail extends CustomerSummary {
  merge_candidate: { id: string; code: string | null; name: string | null; verified: boolean; archived: boolean } | null;
  cases: TripCaseListItem[];
  inquiries: Pick<
    TripCaseListItem,
    "id" | "code" | "status" | "created_at" | "trip_title" | "leg_titles" | "duration_days"
  >[];
  recent_activity: {
    id: string;
    at: IsoDateTime;
    action: string;
    entity_type: string;
    entity_label: string | null;
    summary: string | null;
    actor: { id: string | null; name: string | null };
  }[];
}

/** POST /booking/customers body (backend NewCustomer, extra=forbid). */
export interface NewCustomerBody {
  name: string;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  contact_consent: boolean;
}

/** PATCH /booking/customers/{ref} body (backend CustomerPatch, extra=forbid). */
export interface CustomerPatchBody {
  name?: string;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  is_blocked?: boolean;
}

/** PATCH answer: the customer row (not the summary) plus the fields that changed. */
export interface CustomerPatchResult {
  id: string;
  code: string | null;
  name: string | null;
  email: string | null;
  phone: string | null;
  address: string | null;
  verified: boolean;
  is_blocked: boolean;
  needs_merge_review: boolean;
  source: CustomerSource | null;
  changed: string[];
}

// ── Notifications ────────────────────────────────────────────────────────────
export interface StaffNotification {
  id: string;
  type: string;
  title: string | null;
  message: string | null;
  entity_type: string | null;
  entity_id: string | null;
  data: Record<string, unknown>;
  created_at: IsoDateTime;
  read: boolean;
}

export interface NotificationFeed extends CursorPage<StaffNotification> {
  unread_count: number;
}

// ── Reference + audit ────────────────────────────────────────────────────────
export interface SettingsResponse {
  values: Record<string, unknown>;
  items: { key: string; value: unknown; description: string | null; updated_at: IsoDateTime }[];
}

export interface Country {
  iso2: string;
  name: string;
}

export interface AuditLogItem {
  id: string;
  at: IsoDateTime;
  actor: { type: string; id: string | null; name: string | null };
  action: string;
  entity_type: string;
  entity_id: string | null;
  entity_label: string | null;
  summary: string | null;
  before: unknown;
  after: unknown;
}

/** GET /booking/audit-logs: a keyset page plus `names` (AA-1226), the display name of each record id and of each id
 *  inside the page's before / after snapshots that the server could resolve (lower-case UUID keys). */
export interface AuditLogPage extends CursorPage<AuditLogItem> {
  names?: Record<string, string>;
  /** AA-1405: with auto_decided / auto_rule, the listed rows per rule over every page (most first). */
  by_rule?: { rule: string; label: string; count: number }[];
}

export interface HealthResponse {
  status: string;
  service: string;
  git_sha: string;
}
