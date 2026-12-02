// ui/booking/audit.ts
// AA-683 — how an audit row (booking.audit_logs, GET /booking/audit-logs) reads in the UI: action badge tone
// (UI spec §1.3: CREATE → success · UPDATE → info · STATUS → warning · DELETE/BLOCK → danger), the
// upper-case action label, entity type names, and the page a row's entity opens.

import type { AuditLogItem } from "@/lib/api/types";
import type { BookingTone } from "./StatusBadge";

/** The `entity_type` values the backend writes today (app/audit.py callers + inquiry intake). */
export const AUDIT_ENTITY_LABEL: Record<string, string> = {
  trip_case: "Trip case",
  trip_case_version: "Proposal version",
  customer: "Customer",
  staff_user: "Staff",
  supplier: "Supplier",
  supplier_contract: "Supplier contract",
  supplier_rate: "Supplier rate",
  hotel: "Hotel",
  hotel_room_type: "Room type",
  service: "Service",
  pricing_rule: "Pricing rule",
  fx_rate: "FX rate",
  trip_plan: "Trip plan",
  departure: "Departure",
  b2b_hold: "B2B hold",
  b2b_partner: "B2B partner",
  retention: "Retention",
  // AA-1128 B3 (S283 audit): every entity type the backend writes has a label and a filter option.
  price_list_version: "Price list version",
  tenant: "Agency",
  agency_invoice: "Agency invoice",
  agency_payment: "Agency payment",
  agency_billing_export: "Agency billing export",
  cancellation_policy: "Cancellation policy",
  country_profile: "Country profile",
  destination_profile: "Destination profile",
  departure_cost: "Departure cost",
  entity_media: "Photo",
  job: "Background job",
  partner_rate_card: "Agency rate card",
  partner_tier: "Agency tier",
  partner_tier_discount: "Agency tier discount",
  pricing_policy: "Pricing policy",
  supplier_bill: "Supplier bill",
  supplier_booking: "Supplier booking",
  supplier_order: "Supplier order",
  terms_clause: "Terms clause",
  trip_case_check: "Trip check",
  // AA-1157: an owner's read-only "view as a lower role" session (start with the role's full permission list, end).
  staff_view_as: "View as",
};

export function auditEntityLabel(entityType: string): string {
  return AUDIT_ENTITY_LABEL[entityType] ?? entityType.replace(/_/g, " ");
}

type VerbRef = Pick<AuditLogItem, "action"> & Partial<Pick<AuditLogItem, "before" | "after">>;

/** The verb of a row: the last part of the action, except that a `staff.updated` row that switched `active` reads as
 *  what it did (AA-996: the Deactivate dialog writes `staff.updated` with `active` false and a reason). */
export function auditVerb(row: VerbRef): string {
  const verb = row.action.split(".").pop() ?? row.action;
  if (row.action === "staff.updated" && isRecord(row.before) && isRecord(row.after) && row.before.active !== row.after.active) {
    if (row.after.active === false) return "deactivated";
    if (row.after.active === true) return "activated";
  }
  return verb;
}

// UI spec §1.3 action classes (AA-996 Figma audit: the colour must tell the class). Anchored on the verb, so
// `unblocked` / `unassigned` stay updates (info).
const DANGER_RE = /^(archived|blocked|deleted|cancel|case_cancelled|voided|declined|deactivat|removed|personal_data_cleared|expired)/;
const STATUS_RE = /^(status_changed|sent|approved|verified|confirmed|published|accepted|activated|superseded|amended|reminded|extended|requested|rerequested|incident_flagged|held)/;
const CREATE_RE = /^(created|provisioned|opened|recorded|added|uploaded|placed|generated)/;

/** Spec §1.3 tone of a row: CREATE → success · UPDATE → info · STATUS → warning · DELETE / BLOCK / VOID → danger.
 *  Accepts a bare action string too (`trip_case.status_changed`). */
export function auditActionTone(row: VerbRef | string): BookingTone {
  const verb = auditVerb(typeof row === "string" ? { action: row } : row);
  if (DANGER_RE.test(verb)) return "danger";
  if (STATUS_RE.test(verb)) return "warning";
  if (CREATE_RE.test(verb)) return "success";
  return "info";
}

/** `trip_case_version.items_replaced` → `items replaced` (rendered upper-case by the Pill). */
export function auditActionLabel(row: VerbRef | string): string {
  return auditVerb(typeof row === "string" ? { action: row } : row).replace(/_/g, " ");
}

type AuditRef = Pick<AuditLogItem, "action" | "entity_type" | "entity_id" | "entity_label" | "after">;

/** The record's display label: the stored `entity_label`, else the `code` in `after` (inquiry intake rows,
 *  written by the system without a label, carry `after.code = TC-…`). */
export function auditRecordLabel(row: Pick<AuditLogItem, "entity_label" | "after">): string | null {
  if (row.entity_label) return row.entity_label;
  const code = isRecord(row.after) ? row.after.code : undefined;
  return typeof code === "string" && code ? code : null;
}

/** AA-1226: the label a person reads for the row's record, never an id: the name the server resolved for the record
 *  id (`names`, GET /booking/audit-logs), else the stored label or `after.code` unless it looks like an id (`idLike`:
 *  the kit `looksLikeId`, passed in so this file stays import-free for its Node test), else null (the page then shows
 *  the record type alone). */
export function auditRecordName(
  row: Pick<AuditLogItem, "entity_id" | "entity_label" | "after">,
  names: Readonly<Record<string, string>> | undefined,
  idLike: (text: string) => boolean,
): string | null {
  const resolved = row.entity_id ? names?.[row.entity_id.toLowerCase()] : undefined;
  if (resolved) return resolved;
  const stored = auditRecordLabel(row);
  return stored && !idLike(stored) ? stored : null;
}

/** AA-1226: Booking words for field keys the kit cannot guess (ChangeDiff `fieldLabels`); other keys are put in
 *  words by the kit (`start_date` -> "Start date", `trip_plan_id` -> "Trip plan"). */
export const AUDIT_FIELD_LABEL: Readonly<Record<string, string>> = {
  pax: "Travellers",
  pax_adults: "Adults",
  pax_children: "Children",
  source_id: "Tour",
  trip_plan_source_id: "Tour",
  source_tour_id: "Tour",
  party_tenant_id: "Agency",
  tenant_id: "Agency",
  partner_id: "Agency",
  m2m_client_id: "API client",
  cis_user_id: "Staff member",
  actor_ref: "Staff member",
  owner_self_approved: "Approved by the business owner alone",
  b2b_price: "Agency price",
  fx_rate_per_usd: "FX rate per USD",
};

/** The page of the row's entity, when the label or id is enough to build it; otherwise null. A deleted
 *  version has no page left to open. */
export function auditEntityHref(row: AuditRef): string | null {
  const label = auditRecordLabel(row) ?? "";
  if (row.entity_type === "trip_case") {
    if (/^TC-\d+$/.test(label)) return `/cases/${encodeURIComponent(label)}`;
    // The case page also resolves a case by its UUID (GET /booking/trip-cases/{uuid}).
    return row.entity_id ? `/cases/${encodeURIComponent(row.entity_id)}` : null;
  }
  if (row.entity_type === "trip_case_version") {
    if (/\.deleted$/.test(row.action)) return null;
    const m = /^(TC-\d+) V(\d+)$/.exec(label);
    if (m) return `/cases/${encodeURIComponent(m[1])}/proposals/${m[2]}`;
  }
  // AA-1046: a customer row (the retired B2C records) has no page to open.
  if (row.entity_type === "staff_user" && row.entity_id) return `/staff/${encodeURIComponent(row.entity_id)}`;
  // The supplier and service pages resolve a record by its UUID as well as its code.
  if (row.entity_type === "supplier" && row.entity_id) return `/suppliers/${encodeURIComponent(row.entity_id)}`;
  if (row.entity_type === "service" && row.entity_id) return `/services/${encodeURIComponent(row.entity_id)}`;
  return null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
