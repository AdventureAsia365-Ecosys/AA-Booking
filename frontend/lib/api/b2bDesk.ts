// lib/api/b2bDesk.ts
// AA-975 (bk-022) — typed calls for the B2B desk (backend routers/b2b_desk.py, app/b2b/desk.py). Read b2b_desk.read,
// write b2b_desk.write (admin, sales, contracting).
//
//   GET  /booking/b2b-desk/summary                                         open / overdue / due-soon lines, open incidents
//   GET  /booking/b2b-desk/on-request?state=open|answered|all&limit&offset  on-request lines of confirmed B2B bookings
//   POST /booking/b2b-desk/on-request/{hold_id}/lines/{line_ref}/accept | /decline {decline_code}
//   GET  /booking/b2b-desk/departures?from&to                              departures, seats, agencies, open incident
//   GET  /booking/b2b-desk/departures/{id}/incidents · POST (incident_code) = "Flag incident on departure"
//   POST /booking/b2b-desk/incidents/{id}/clear
//   POST /booking/b2b-desk/departure-checks/runs {dry_run} (AA-1073; called through lib/api/departures.ts)
//
// Agencies learn every answer, flag and clear as events on booking.b2b.v1 GET /events. No free text anywhere: an
// incident is a code, so it can never carry traveller data.

import { bkGet, bkSend } from "./client";
import type { IsoDate, IsoDateTime } from "./types";
import type { LineWarning } from "@/ui/booking/doubleDinner";

const enc = encodeURIComponent;

export const DECLINE_CODES = ["sold_out", "supplier_unavailable", "minimum_not_met", "other"] as const;
export type DeclineCode = (typeof DECLINE_CODES)[number];
/** AA-1355 (S308): the codes staff can pick for a new decline. AA runs a tour for any party, so "minimum group size not
 *  met" is never offered; it stays in DECLINE_CODES / DECLINE_LABEL to show lines declined before. */
export const NEW_DECLINE_CODES = DECLINE_CODES.filter((c) => c !== "minimum_not_met");
export const DECLINE_LABEL: Record<DeclineCode, string> = {
  sold_out: "Sold out",
  supplier_unavailable: "Supplier unavailable",
  minimum_not_met: "Minimum group size not met",
  other: "Other",
};

export const INCIDENT_CODES = ["weather", "road", "health", "political", "supplier", "other"] as const;
export type IncidentCode = (typeof INCIDENT_CODES)[number];
export const INCIDENT_LABEL: Record<IncidentCode, string> = {
  weather: "Weather",
  road: "Road / access",
  health: "Health",
  political: "Political / security",
  supplier: "Supplier",
  other: "Other",
};

export type LineState = "open" | "answered" | "all";
export type Sla = "on_time" | "due_soon" | "overdue" | "answered" | "closed";

export interface PersonRef {
  id: string;
  name: string | null;
}

export interface OnRequestLine {
  hold_id: string;
  line_ref: string;
  status: "on_request" | "confirmed" | "declined" | "cancelled";
  sla: Sla;
  answer_due_at: IsoDateTime | null;
  requested_at: IsoDateTime;
  answered_at: IsoDateTime | null;
  answered_by: PersonRef | null;
  decline_code: DeclineCode | null;
  trip_case: { id: string; code: string };
  proposal_ref: string;
  partner: { id: string; agency_name: string; tenant_id: string };
  component: { id: string; kind: string; label: string | null; supplier: { id: string; name: string } | null };
  service_date: IsoDate;
  nights: number | null;
  pax: { adult: number; child: number; infant: number };
  seats: number;
  departure: { id: string; start_date: IsoDate } | null;
  /** AA-682 D13: a live supplier booking covers this line; it is answered from the case's Suppliers tab. */
  supplier_booking?: string | null;
  /** AA-1369: the line's double-dinner warnings as quoted (a warning only; the price is as quoted). */
  warnings?: LineWarning[];
  /** AA-1355 (S308): fewer travellers than the supplier's own minimum; AA priced and sold it anyway (any party, FIT),
   *  so staff ask the supplier to confirm. basis: rate_band, price_version, addon_offer. */
  party_note?: { min_party: number; basis: string[] } | null;
  /** B2B desk UX: accepted by the system on its suppliers' confirmation (no staff member). */
  auto_accepted?: boolean;
}

export interface OnRequestPage {
  items: OnRequestLine[];
  total: number;
  limit: number;
  offset: number;
  state: LineState;
}

export interface DeskSummary {
  on_request: { open: number; overdue: number; due_soon: number };
  open_incidents: number;
  /** AA-1073: scheduled departures flagged on their decision date, still short of their minimum. */
  departures_at_risk?: number;
  due_soon_hours: number;
  // B2B desk UX: every tab's count from its list's own query (same test-data filter), so tile = badge = list.
  supplier_requests?: { open: number; overdue: number; answered: number; all: number };
  supplier_gate?: { waiting: number };
  agency_bookings?: { awaiting_approval: number };
  include_test?: boolean;
}

export interface Incident {
  id: string;
  departure_id: string;
  incident_code: IncidentCode;
  flagged_at: IsoDateTime;
  flagged_by: PersonRef;
  cleared_at: IsoDateTime | null;
  cleared_by: PersonRef | null;
  partners_notified?: number;
}

export interface DeskDeparture {
  id: string;
  trip_plan_id: string;
  source_id: string;
  tour_title: string | null;
  start_date: IsoDate;
  capacity: number;
  held: number;
  sold: number;
  available: number;
  status: "scheduled" | "guaranteed" | "cancelled";
  auto_confirm: boolean;
  partners: number;
  open_incident: Incident | null;
  // AA-1073 (bk-046): minimum to operate (0 = none), the decision date, the at-risk flag and agency allotments.
  min_to_operate: number;
  decision_date: IsoDate;
  at_risk: boolean;
  allotted: number;
  allotment_unused: number;
}

export interface DeskDepartures {
  items: DeskDeparture[];
  from: IsoDate;
  to: IsoDate;
}

export const b2bDeskApi = {
  summary: (includeTest = false) => bkGet<DeskSummary>("b2b-desk/summary", { include_test: includeTest }),
  onRequest: (q: { state?: LineState; limit?: number; offset?: number; include_test?: boolean }) =>
    bkGet<OnRequestPage>("b2b-desk/on-request", q),
  // AA-1358: an administrator's reason accepts a line without its supplier's confirmation (409 supplier_not_confirmed
  // without one).
  accept: (holdId: string, lineRef: string, overrideReason?: string | null) =>
    bkSend<OnRequestLine>(`b2b-desk/on-request/${enc(holdId)}/lines/${enc(lineRef)}/accept`, {
      body: overrideReason ? { override_reason: overrideReason } : undefined,
    }),
  decline: (holdId: string, lineRef: string, declineCode: DeclineCode) =>
    bkSend<OnRequestLine>(`b2b-desk/on-request/${enc(holdId)}/lines/${enc(lineRef)}/decline`, {
      body: { decline_code: declineCode },
    }),
  departures: (q: { from?: string; to?: string }) => bkGet<DeskDepartures>("b2b-desk/departures", q),
  incidents: (departureId: string) => bkGet<{ items: Incident[] }>(`b2b-desk/departures/${enc(departureId)}/incidents`),
  flag: (departureId: string, incidentCode: IncidentCode) =>
    bkSend<Incident>(`b2b-desk/departures/${enc(departureId)}/incidents`, { body: { incident_code: incidentCode } }),
  clear: (incidentId: string) => bkSend<Incident>(`b2b-desk/incidents/${enc(incidentId)}/clear`),
};
