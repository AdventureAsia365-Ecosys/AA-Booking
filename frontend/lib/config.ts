// lib/config.ts
// AA-683 — runtime configuration. Server-only values are read through functions (never inlined into
// the browser bundle); NEXT_PUBLIC_* values are inlined at build time and must be referenced literally.
//
// Dev defaults (UI spec §6, ADR 0004 O2): the Booking REST API execute-api stage until
// api-booking.lumiguides.it.com has its ACM certificate, and the live CIS API.

export const DEV_BOOKING_API_URL = "https://api-booking.lumiguides.it.com"; // custom domain (ADR 0004 O2); same API as the execute-api stage
export const DEV_CIS_API_URL = "https://api-cis.lumiguides.it.com";
export const DEV_CIS_ADMIN_URL = "https://aa-cis.lumiguides.it.com";

function trimSlash(url: string): string {
  return url.replace(/\/+$/, "");
}

/** Booking API base (server only). Paths are appended as `/booking/...`. */
export function bookingApiUrl(): string {
  return trimSlash(process.env.BOOKING_API_URL || DEV_BOOKING_API_URL);
}

/** CIS API base (server only), the documented `CIS_API_URL` (AA-1201: the Web Vitals ingest of app/api/web-vitals). */
export function cisApiUrl(): string {
  return trimSlash(process.env.CIS_API_URL || DEV_CIS_API_URL);
}


/** CIS admin web app, for "Managed in CIS" / "Open CIS admin" links. */
export const CIS_ADMIN_URL = trimSlash(process.env.NEXT_PUBLIC_CIS_ADMIN_URL || DEV_CIS_ADMIN_URL);

/** AA-1046 (root ADR 0019 d8, B2B-only model): the B2C half of Booking is retired, so the B2C part is closed for good
 *  (the build switch NEXT_PUBLIC_B2C_INTAKE and the API's B2C_INTAKE_ENABLED are gone). A b2c trip case is read-only
 *  history: the API answers 410 `b2b_only` to every write on one, and ui/booking/b2cFrozen.ts offers none. */
export const B2C_INTAKE_OPEN = false;

/** CIS console entry point. CIS middleware sends /admin/dashboard to the role's landing page (admin:
 *  Overview, reviewer/content: Review Queue); the bare origin redirects to Upload for every role. */
export const CIS_CONSOLE_PATH = "/admin/dashboard";

/** The CIS console link used by the topbar, the account menu and ManagedInCisLink's default. */
export const CIS_CONSOLE_URL = `${CIS_ADMIN_URL}${CIS_CONSOLE_PATH}`;

/** AA-1159: the CIS half of My work (content queues, AA-1156); the Booking half is the dashboard's My work band. */
export const CIS_MY_WORK_PATH = "/admin/my-work";

/** AA-1394: the CIS review queue, where the tour content the staff wrote waits for the business owner's approval (the
 *  "Tour content to approve (CIS)" row of her Today; a link without a number until the cross-app counts ship). */
export const CIS_REVIEW_PATH = "/admin/review";

/** AA-1394: CIS Tenant 360 of one agency (`/admin/tenants/<tenant id>`), linked from the pilot agencies of her Today. */
export const cisTenantPath = (tenantId: string) => `/admin/tenants/${encodeURIComponent(tenantId)}`;

/** CIS public API base for catalog photos (contract catalog.tour.v1: GET {base}{path}?size=small|large, no auth).
 *  A constant on Dev; it becomes configurable together with the production hostnames (AA-818). */
export const CIS_MEDIA_URL = DEV_CIS_API_URL;

/** CIS Platform → Staff: where Booking roles are granted (booking-* Cognito groups, ADR 0006a A1). Staff never sign
 *  in with Google (ADR 0006a A9), so the old NEXT_PUBLIC_GOOGLE_SIGNIN_URL placeholder is gone (AA-680). */
export const CIS_STAFF_PATH = "/admin/platform/staff";
export const CIS_STAFF_URL = `${CIS_ADMIN_URL}${CIS_STAFF_PATH}`;

/** Upstream request timeout for BFF calls, in milliseconds. */
export const UPSTREAM_TIMEOUT_MS = 10_000;
