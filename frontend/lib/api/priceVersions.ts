// lib/api/priceVersions.ts — AA-1091 (bk-054 / bk-055, root ADR 0005b d1, d2, d4, d9): price list versions of a trip
// plan, season calendars and holiday events (backend app/routers/price_versions.py). A hand price is never overwritten:
// a maker drafts a version, submits it with a reason (the diff and impact are frozen), a second person approves it with
// the SHA-256 of the diff they saw. Seasons, holiday events and a plan's calendar have the same maker-checker, with a
// reason on every proposal, withdrawal, removal request and rejection. Makers and checkers are people ({id, name}).
// Dates are inclusive here.
//
//   GET  /booking/catalog/trip-plans/{source_id}/price-versions        versions, which prices which dates, calendar
//   POST /booking/catalog/trip-plans/{source_id}/price-versions        new draft {copy_from, window, label...}
//   GET|PUT /booking/catalog/trip-plans/{source_id}/season-calendar    the plan's calendar / ask for a change (reason)
//   POST /booking/catalog/trip-plans/{source_id}/season-calendar/approve|reject|withdraw   a second person decides
//   GET  /booking/catalog/price-versions?status=pending                every version waiting for approval
//                                       &approvable=me                 AA-1190: only those the caller may approve
//   GET|PUT /booking/catalog/price-versions/{id}                       one version / the maker saves a draft
//   POST /booking/catalog/price-versions/{id}/submit|approve|reject|withdraw, GET …/withdraw-preview
//   GET  /booking/catalog/price-versions/review-sheet                  AA-1400: every pending version, its frozen diff,
//                                                                       eligible + reasons (price_version.approve)
//   POST /booking/catalog/price-versions/approve-batch                 approve the clean ones in one action
//   POST /booking/catalog/price-versions/{id}/repeat                   AA-1446: a draft of the next year (every range + 1 year)
//   GET  /booking/catalog/price-versions/ending                        AA-1446: published versions ending within the
//                                                                       reminder steps that no later version follows
//   GET  /booking/catalog/price-versions/{id}/import-file-drafts       the caller's open drafts of that workbook file
//   POST /booking/catalog/price-versions/{id}/submit-import-file       submit them all with one reason
//   GET|POST /booking/pricing/season-calendars, GET …/{id}?year=, POST …/{id}/ranges, …/{id}/default[/approve|reject]
//   GET  /booking/pricing/season-timeline?year=                        AA-1320: one year of every calendar that says something
//   POST /booking/pricing/season-ranges/{id}/{action}
//   GET|POST /booking/pricing/holiday-events, POST /booking/pricing/holiday-events/{id}/{action}

import { bkGet, bkSend } from "./client";
import type { PriceRowBody } from "@/ui/booking/tripPlans";
import type { PriceRow } from "./tripPlans";
import type { DecimalString, IsoDate, IsoDateTime } from "./types";

const enc = encodeURIComponent;

import type { Person } from "@/ui/booking/priceVersions";
export type { Person };

export const VERSION_STATUSES = ["draft", "pending", "published", "superseded", "rejected", "withdrawn"] as const;
export type VersionStatus = (typeof VERSION_STATUSES)[number];
export type VersionSource = "staff" | "import" | "cost_sheet" | "provisional";
export const SEASON_CODES = ["low", "high", "peak", "festive"] as const;
export type SeasonCode = (typeof SEASON_CODES)[number];

export interface PriceVersion {
  id: string;
  trip_plan_id: string;
  source_id: string;
  version_no: number;
  label: string;
  tariff_year: number;
  travel_from: IsoDate;
  /** Inclusive: the last departure date the version prices. */
  travel_to: IsoDate;
  sale_from: IsoDate | null;
  sale_to: IsoDate | null;
  status: VersionStatus;
  source: VersionSource;
  reason: string | null;
  replaces_id: string | null;
  created_by: Person;
  created_at: IsoDateTime;
  submitted_at: IsoDateTime | null;
  approved_by: Person | null;
  approved_at: IsoDateTime | null;
  rejected_by: Person | null;
  reject_reason: string | null;
  withdrawn_by: Person | null;
  withdraw_reason: string | null;
  diff_sha256: string | null;
  row_count: number;
  /** AA-1471: "simulated - rehearsal" on a simulated price (pilot rehearsal, Dev only); null = a real price. */
  simulated_label?: string | null;
}

export interface DiffRow {
  position: number;
  channel: string;
  currency: string;
  pax_min: number;
  pax_max: number | null;
  season: string | null;
  valid_from: IsoDate;
  valid_to: IsoDate;
  old_amount: DecimalString | null;
  new_amount: DecimalString;
  change_pct: DecimalString | null;
  kind: "added" | "changed" | "unchanged";
  highlight: boolean;
  below_floor: boolean;
  /** AA-1189 D3: AA's margin of a b2b row over the tour's component cost on its first day (tours with components). */
  component_margin?: DecimalString | null;
  component_reason?: string;
}

export interface VersionDiff {
  /** S299: bk-054 migrated versions froze {"rows": [], "migrated": true}; read it through lib/versionDiff.ts. */
  rows: DiffRow[];
  removed?: { channel: string; currency: string; pax_min: number; pax_max: number | null; valid_from: IsoDate; valid_to: IsoDate; old_amount: DecimalString }[];
  summary?: { added: number; changed: number; unchanged: number; removed: number; up: number; down: number; highlighted: number };
  highlight_pct?: DecimalString;
  migrated?: boolean;
  /** AA-1189 D3: the tour has components (agencies are quoted from them; the margin column compares). False: the
   * version's b2b rows are the agency price. Absent on a diff frozen before. */
  component_basis?: boolean;
}

export interface VersionImpact {
  open_quotes?: number;
  departures?: number;
  departure_dates: IsoDate[];
  b2b_rows_changed?: number;
  rows_removed?: number;
  migrated?: boolean;
}

export interface VersionDetail extends PriceVersion {
  items: (PriceRow & { valid_to: IsoDate })[];
  diff: VersionDiff | null;
  impact: VersionImpact | null;
  /** AA-1446: travel dates of the version a series of rows (channel, currency, pax band) leaves unpriced: a warning. */
  gaps?: VersionGap[];
}

export interface VersionGap {
  channel: string;
  currency: string;
  pax_min: number;
  pax_max: number | null;
  from: IsoDate;
  to: IsoDate;
}

/** AA-1446: a published version ending within the reminder steps (Pricing > Policy) with no version after it. */
export interface EndingVersion {
  id: string;
  source_id: string;
  version_no: number;
  label: string;
  travel_from: IsoDate;
  last_day: IsoDate;
  days_left: number;
  step: number | null;
  title: string | null;
  page: string;
}

/** AA-1400: one pending version on the review sheet. `eligible` and `reasons` come from the server (it re-checks
 *  each version when the batch is approved); `diff_sha256` is the SHA-256 of the frozen `diff` shown. */
export interface ReviewSheetItem extends PriceVersion {
  diff: VersionDiff | null;
  impact: VersionImpact | null;
  summary: {
    rows: number;
    added?: number;
    changed?: number;
    unchanged?: number;
    removed?: number;
    highlighted?: number;
    min_change_pct: DecimalString | null;
    max_change_pct: DecimalString | null;
    below_floor: boolean;
  };
  eligible: boolean;
  reasons: string[];
}

export interface ReviewSheet {
  items: ReviewSheetItem[];
  highlight_pct: DecimalString;
  today: IsoDate;
}

/** One row of a batch answer (approve-batch, submit-import-file): done, or refused with the API's code. */
export interface BatchRowResult {
  id: string;
  ok: boolean;
  version_no?: number;
  source_id?: string;
  status?: number;
  code?: string;
  message?: string;
  reasons?: string[];
}

export interface BatchResult {
  batch_id: string;
  batch_size: number;
  approved: number;
  items: BatchRowResult[];
}

export interface InForceSpan {
  version_id: string;
  version_no: number;
  from: IsoDate;
  to: IsoDate;
}

export interface VersionList {
  source_id: string;
  items: PriceVersion[];
  in_force: InForceSpan[];
  calendar: { id: string; name: string | null; default_season: SeasonCode } | null;
}

export interface WithdrawPreview {
  priced_by: InForceSpan[];
  unquotable: { from: IsoDate; to: IsoDate }[];
}

export interface DraftFacts {
  label?: string | null;
  tariff_year?: number | null;
  travel_from: IsoDate;
  travel_to: IsoDate;
  sale_from?: IsoDate | null;
  sale_to?: IsoDate | null;
  reason?: string | null;
}

export const priceVersionsApi = {
  list: (sourceId: string) => bkGet<VersionList>(`catalog/trip-plans/${enc(sourceId)}/price-versions`),
  create: (sourceId: string, body: Partial<DraftFacts> & { copy_from?: string }) =>
    bkSend<VersionDetail>(`catalog/trip-plans/${enc(sourceId)}/price-versions`, { body }),
  // AA-1190: approvable "me" = only the versions the caller may approve (the My work tile's view)
  pending: (approvable?: "me") =>
    bkGet<{ items: PriceVersion[] }>("catalog/price-versions", { status: "pending", ...(approvable ? { approvable } : {}) }),
  get: (id: string) => bkGet<VersionDetail>(`catalog/price-versions/${enc(id)}`),
  save: (id: string, body: DraftFacts & { items: PriceRowBody[]; below_floor_reason?: string | null }) =>
    bkSend<VersionDetail>(`catalog/price-versions/${enc(id)}`, { method: "PUT", body }),
  submit: (id: string, reason: string) => bkSend<VersionDetail>(`catalog/price-versions/${enc(id)}/submit`, { body: { reason } }),
  approve: (id: string, diffSha256: string) =>
    bkSend<VersionDetail>(`catalog/price-versions/${enc(id)}/approve`, { body: { diff_sha256: diffSha256 } }),
  reject: (id: string, reason: string) => bkSend<VersionDetail>(`catalog/price-versions/${enc(id)}/reject`, { body: { reason } }),
  withdraw: (id: string, reason: string) =>
    bkSend<VersionDetail>(`catalog/price-versions/${enc(id)}/withdraw`, { body: { reason } }),
  withdrawPreview: (id: string) => bkGet<WithdrawPreview>(`catalog/price-versions/${enc(id)}/withdraw-preview`),
  reviewSheet: () => bkGet<ReviewSheet>("catalog/price-versions/review-sheet"),
  approveBatch: (items: { id: string; diff_sha256: string }[]) =>
    bkSend<BatchResult>("catalog/price-versions/approve-batch", { body: { items } }),
  repeat: (id: string) => bkSend<VersionDetail>(`catalog/price-versions/${enc(id)}/repeat`, { body: {} }),
  ending: () => bkGet<{ steps: number[]; today: IsoDate; items: EndingVersion[] }>("catalog/price-versions/ending"),
  importFileDrafts: (id: string) => bkGet<{ items: PriceVersion[] }>(`catalog/price-versions/${enc(id)}/import-file-drafts`),
  submitImportFile: (id: string, reason: string) =>
    bkSend<{ submitted: number; items: BatchRowResult[] }>(`catalog/price-versions/${enc(id)}/submit-import-file`, {
      body: { reason },
    }),
  planCalendar: (sourceId: string) => bkGet<PlanCalendar>(`catalog/trip-plans/${enc(sourceId)}/season-calendar`),
  requestCalendar: (sourceId: string, calendarId: string | null, reason: string) =>
    bkSend<PlanCalendar>(`catalog/trip-plans/${enc(sourceId)}/season-calendar`, {
      method: "PUT",
      body: { season_calendar_id: calendarId, reason },
    }),
  decideCalendar: (sourceId: string, action: "approve" | "reject" | "withdraw", reason?: string) =>
    bkSend<PlanCalendar>(`catalog/trip-plans/${enc(sourceId)}/season-calendar/${action}`, {
      body: { reason: reason ?? null },
    }),
};

/** A plan's sell-side calendar and the change a second person still has to approve. */
export interface PlanCalendar {
  source_id: string;
  season_calendar_id: string | null;
  season_calendar_name: string | null;
  request: {
    season_calendar_id: string | null;
    season_calendar_name: string | null;
    requested_by: Person;
    requested_at: IsoDateTime;
    reason: string;
  } | null;
}

// ── Seasons and holiday events ──────────────────────────────────────────────

import type { ChangeAction, ChangeState } from "@/ui/booking/priceVersions";
export type { ChangeAction, ChangeState };

export interface SeasonCalendar {
  id: string;
  owner_kind: "destination" | "supplier_contract";
  destination_id: string | null;
  supplier_contract_id: string | null;
  name: string;
  default_season: SeasonCode;
  pending_default_season: SeasonCode | null;
  default_requested_by: Person | null;
  default_request_reason: string | null;
  created_by: Person;
  ranges: number;
  waiting: number;
  plans: number;
  /** AA-1190: the waiting changes of this calendar the viewer may approve (ranges, removals, the default season;
   *  0 without season.approve). The `?approvable=me` view and the My work tile count these. */
  approvable?: number;
}

export interface SeasonRange {
  id: string;
  calendar_id: string;
  kind: "season" | "stop_sale";
  season_code: SeasonCode | null;
  date_from: IsoDate | null;
  date_to: IsoDate | null;
  holiday_country: string | null;
  holiday_code: string | null;
  days_before: number;
  days_after: number;
  /** The maker's reason for the range (required). */
  note: string;
  status: "pending" | "approved" | "rejected" | "withdrawn";
  state: ChangeState;
  created_by: Person;
  decided_by: Person | null;
  reject_reason: string | null;
  withdraw_reason: string | null;
  end_requested_by: Person | null;
  end_reason: string | null;
  ended_by: Person | null;
}

export interface CalendarDetail extends SeasonCalendar {
  ranges_list?: never;
  year?: number;
  segments?: { from: IsoDate; to: IsoDate; season: SeasonCode }[];
  stop_sales?: { from: IsoDate; to: IsoDate }[];
}

/** AA-1320: one year of a calendar with a season other than low, a stop-sale (pending ones count) or a holiday event to
 *  follow (backend app/pricing/season_timeline.py). Days are inside the year asked for. */
export interface SeasonTimelineItem {
  calendar_id: string;
  name: string;
  owner_kind: SeasonCalendar["owner_kind"];
  /** Both null for a supplier contract and when the catalog cannot be read; the code alone is null for a country that
   *  is not in `booking.countries`. */
  country_iso2: string | null;
  country_name: string | null;
  plans: number;
  segments: { from: IsoDate; to: IsoDate; season: SeasonCode }[];
  stop_sales: { from: IsoDate; to: IsoDate }[];
  festive: { from: IsoDate; to: IsoDate; country: string; code: string; name: string }[];
  missing_events: { country: string; code: string }[];
}

export interface HolidayEvent {
  id: string;
  country_iso2: string;
  code: string;
  name: string;
  year: number;
  date_from: IsoDate;
  date_to: IsoDate;
  /** The maker's reason for the event row (required). */
  reason: string;
  status: "pending" | "approved" | "rejected" | "withdrawn";
  state: ChangeState;
  created_by: Person;
  decided_by: Person | null;
  reject_reason: string | null;
  withdraw_reason: string | null;
  end_requested_by: Person | null;
  end_reason: string | null;
  ended_by: Person | null;
  calendars: number;
}

export interface RangeBody {
  kind: "season" | "stop_sale";
  season_code?: SeasonCode | null;
  date_from?: IsoDate | null;
  date_to?: IsoDate | null;
  holiday_country?: string | null;
  holiday_code?: string | null;
  days_before?: number;
  days_after?: number;
  note: string;
}

/** AA-1128 B1: the season calendar step of the last finished catalog sync (null before the first run). */
export interface SeasonSync {
  finished_at: IsoDateTime | null;
  picked: number;
  assigned: number;
  calendars_created: number;
  no_tour: number;
  no_destination: number;
  timed_out: number;
  not_tried: number;
  /** S291 (bk-075): tours without a calendar left out because their last check is recent (absent on older runs). */
  deferred?: number;
  /** Why the step did not run ("TimeoutError", "policy_unavailable", ...); null when it ran. */
  skipped: string | null;
  /** Skipped, or a catalog read was cut: the run did not try its whole batch. */
  degraded: boolean;
}

export interface SeasonCalendarList {
  items: SeasonCalendar[];
  season_codes: SeasonCode[];
  /** AA-1128: present once the API serves it. */
  sync?: SeasonSync | null;
  plans?: number;
  plans_without_calendar?: number;
}

export const seasonsApi = {
  calendars: (ownerKind?: string) => bkGet<SeasonCalendarList>("pricing/season-calendars", { owner_kind: ownerKind }),
  create: (body: { owner_kind: string; destination_id?: string | null; supplier_contract_id?: string | null; name: string }) =>
    bkSend<CalendarDetail>("pricing/season-calendars", { body }),
  calendar: (id: string, year?: number) =>
    bkGet<CalendarDetail & { ranges: SeasonRange[] }>(`pricing/season-calendars/${enc(id)}`, { year }),
  timeline: (year: number) => bkGet<{ year: number; items: SeasonTimelineItem[] }>("pricing/season-timeline", { year }),
  proposeRange: (id: string, body: RangeBody) => bkSend<SeasonRange>(`pricing/season-calendars/${enc(id)}/ranges`, { body }),
  proposeDefault: (id: string, code: SeasonCode, reason: string) =>
    bkSend<CalendarDetail>(`pricing/season-calendars/${enc(id)}/default`, { body: { default_season: code, reason } }),
  decideDefault: (id: string, decision: "approve" | "reject", reason?: string) =>
    bkSend<CalendarDetail>(`pricing/season-calendars/${enc(id)}/default/${decision}`, { body: { reason: reason ?? null } }),
  decideRange: (id: string, action: ChangeAction, reason?: string) =>
    bkSend<SeasonRange>(`pricing/season-ranges/${enc(id)}/${action}`, { body: { reason: reason ?? null } }),
  // AA-1190: approvable "me" = only the waiting changes the viewer may approve (the My work tile's view)
  events: (country?: string, year?: number, approvable?: "me") =>
    bkGet<{ items: HolidayEvent[]; countries: { iso2: string; name: string }[] }>("pricing/holiday-events", { country, year, approvable }),
  proposeEvent: (body: { country_iso2: string; code: string; name: string; date_from: IsoDate; date_to: IsoDate; reason: string }) =>
    bkSend<HolidayEvent>("pricing/holiday-events", { body }),
  decideEvent: (id: string, action: ChangeAction, reason?: string) =>
    bkSend<HolidayEvent>(`pricing/holiday-events/${enc(id)}/${action}`, { body: { reason: reason ?? null } }),
};
