// app/api/booking/[...path]/route.ts
// AA-683 — the BFF proxy (UI spec §6): browser → /api/booking/<path> → <BOOKING_API_URL>/booking/<path>
// with `Authorization: Bearer <Booking JWT>` from the httpOnly cookie. The browser never holds a token.
//
// - Company e-mail session (AA-680: bk_staff_rt refresh cookie, path /api): the Cognito access token is refreshed
//   (single-flight, lib/cognito.ts) when it is missing or under 2 minutes from expiry, and once more if the API still
//   answers 401; the rotated cookies are set on the answer. A revoked / expired refresh token ends the session (401).
// - No company e-mail session → 401 (the page sends the user to /login). AA-911 (S271): the legacy CIS password
//   session (bk_cis_session, re-minted through CIS /auth/booking-token) is retired with the bridge.
// - Only JSON bodies are forwarded; the upstream status and body pass through. Bodies are capped at 1 MB, except a
//   supplier photo upload (AA-835: POST hotels|services/<ref>/media, the image as base64 JSON, at most 3 MB of image
//   = 4 MiB of text), which gets just under Vercel's 4.5 MB function body limit.
// - The only request header passed on besides the token is `Idempotency-Key` (AA-682 S3: invoices and payments), checked
//   to 8-200 printable ASCII characters.
// - Path segments are re-encoded and `.` / `..` are refused, so a request can never leave /booking/.
// - AA-1157: inside the owner's read-only "view as a lower role" (httpOnly cookie bk_view_as, lib/viewAs.ts) every
//   write is refused here (403 view_as_read_only, never forwarded; one structured log line
//   "booking_view_as_write_refused" is its trace) and every read carries the view header; a 409 view_as_ended from
//   the API clears the cookie. The view's start / end go through app/api/view-as/route.ts only.

import { NextRequest, NextResponse } from "next/server";
import { bookingApiUrl, UPSTREAM_TIMEOUT_MS } from "@/lib/config";
import { ACCESS_COOKIE, clearSessionCookies, needsRefresh } from "@/lib/session";
import {
  CognitoAuthError,
  readRefreshCookie,
  refreshStaffTokens,
  setStaffSessionCookies,
  type StaffRefreshCookie,
  type StaffTokens,
} from "@/lib/cognito";
import { isSameOrigin } from "@/lib/sameOrigin";
import { VIEW_AS_COOKIE, VIEW_AS_READ_ONLY, isViewEnded, proxyRefusal, refusedWriteLog, viewAsHeaders } from "@/lib/viewAs";
import { clearViewAsCookie } from "@/lib/viewAsCookie";

export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 1_000_000;
const MEDIA_MAX_BODY_BYTES = 4_400_000;
// AA-682 S1: operations documents (POST ops-files, a voucher / confirmation as base64 JSON, at most 3 MB of file).
// AA-1029: a supplier rate sheet (POST suppliers/<ref>/rate-sheets, the .xlsx as base64 JSON, at most 2 MB of file).
// AA-1091: the price setup workbook (POST catalog/price-import, the .xlsx as base64 JSON, at most 2 MB of file).
// AA-1187: the supplier pack (POST supplier-packs, the .xlsx as base64 JSON, at most 2 MB of file).
// AA-1430: the DMC list (POST supplier-lists, the .xlsx as base64 JSON, at most 2 MB of file).
const MEDIA_UPLOAD_PATH = /^((hotels|services)\/[^/]+\/media|ops-files|suppliers\/[^/]+\/rate-sheets|catalog\/price-import|supplier-packs|supplier-lists)$/;
// AA-1030 G3: content-disposition carries the server's file name of a download (the agency tariff CSV).
const PASS_HEADERS = ["content-type", "cache-control", "retry-after", "content-disposition"];

type Ctx = { params: Promise<{ path: string[] }> };

function json(status: number, detail: string, message: string) {
  return NextResponse.json({ detail, message }, { status });
}

function endSession(status: number, detail: string, message: string) {
  const res = json(status, detail, message);
  clearSessionCookies(res);
  return res;
}

/** The answer the BFF gives itself, before any token is read: a bad path, a cross-site write, or a write inside the
 *  owner's view (AA-1157: refused here, never forwarded, with one structured log line as its trace). */
function refuseEarly(req: NextRequest, path: string[], viewCookie: string | undefined): NextResponse | null {
  if (!path?.length || path.some((s) => s === "." || s === ".." || s.includes("\\"))) {
    return json(400, "bad_path", "Invalid API path.");
  }
  // Defence in depth on top of SameSite=Lax: a write must come from this origin.
  if (!isRead(req.method) && !isSameOrigin(req)) return json(403, "bad_origin", "Cross-site request refused.");
  const viewRefused = proxyRefusal(req.method, path.join("/"), viewCookie);
  if (!viewRefused) return null;
  if (viewRefused === VIEW_AS_READ_ONLY) console.warn(refusedWriteLog(req.method, `/booking/${path.join("/")}`, viewCookie));
  return json(403, viewRefused, "View-as is read-only: go back to change anything.");
}

function isRead(method: string): boolean {
  return method === "GET" || method === "HEAD";
}

/** The JSON body to forward (undefined for a read or an empty body), or the 413 answer. */
async function readBody(req: NextRequest, path: string[]): Promise<{ body?: string } | NextResponse> {
  if (isRead(req.method)) return {};
  const body = await req.text();
  const limit = req.method === "POST" && MEDIA_UPLOAD_PATH.test(path.join("/")) ? MEDIA_MAX_BODY_BYTES : MAX_BODY_BYTES;
  if (body.length > limit) return json(413, "body_too_large", "Request body is too large.");
  return { body: body || undefined };
}

/** The upstream request headers: the token, the JSON type for a body, a checked Idempotency-Key, the view header. */
function upstreamHeaders(req: NextRequest, access: string, hasBody: boolean, viewCookie?: string): Record<string, string> {
  const idempotencyKey = req.headers.get("idempotency-key");
  const forwardKey = idempotencyKey && /^[\x21-\x7e]{8,200}$/.test(idempotencyKey) ? idempotencyKey : null;
  return {
    Authorization: `Bearer ${access}`,
    Accept: "application/json",
    ...(hasBody ? { "Content-Type": "application/json" } : {}),
    ...(forwardKey ? { "Idempotency-Key": forwardKey } : {}),
    ...viewAsHeaders(viewCookie),
  };
}

/** The upstream answer passed through: status, body and the allowed headers; a 409 view_as_ended clears the view
 *  cookie (AA-1157) and rotated sign-in cookies are set. */
async function passThrough(
  upstream: Response, viewCookie: string | undefined, rotated: StaffTokens | null, rt: StaffRefreshCookie,
): Promise<NextResponse> {
  const headers = new Headers();
  for (const h of PASS_HEADERS) {
    const v = upstream.headers.get(h);
    if (v) headers.set(h, v);
  }
  const payload = upstream.status === 204 ? null : await upstream.arrayBuffer();
  const out = new NextResponse(payload, { status: upstream.status, headers });
  if (upstream.status === 409 && viewCookie && payload && endsView(payload)) clearViewAsCookie(out);
  if (rotated) setStaffSessionCookies(out, rotated, rt.sessionEnd, rt.refreshToken);
  return out;
}

async function handler(req: NextRequest, { params }: Ctx) {
  const { path } = await params;
  const viewCookie = req.cookies.get(VIEW_AS_COOKIE)?.value;
  const early = refuseEarly(req, path, viewCookie);
  if (early) return early;

  const rt = readRefreshCookie(req);
  if (!rt) return endSession(401, "not_signed_in", "Your session has ended. Sign in again.");

  let access = req.cookies.get(ACCESS_COOKIE)?.value ?? "";
  let rotated: StaffTokens | null = null;

  async function remint(): Promise<NextResponse | null> {
    try {
      rotated = await refreshStaffTokens(rt!.refreshToken);
    } catch (e) {
      if (e instanceof CognitoAuthError && e.code === "unreachable") {
        return json(503, "auth_unavailable", "Company sign-in is not answering right now. Try again in a moment.");
      }
      return endSession(401, "session_expired", "Your session has ended. Sign in again.");
    }
    access = rotated.accessToken;
    return null;
  }

  if (needsRefresh(access)) {
    const failed = await remint();
    if (failed) return failed;
  }

  const read = await readBody(req, path);
  if (read instanceof NextResponse) return read;
  const { body } = read;

  const url = `${bookingApiUrl()}/booking/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;
  const send = () =>
    fetch(url, {
      method: req.method,
      headers: upstreamHeaders(req, access, body !== undefined, viewCookie),
      body,
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
      cache: "no-store",
    });

  let upstream: Response;
  try {
    upstream = await send();
    if (upstream.status === 401 && !rotated) {
      const failed = await remint();
      if (failed) return failed;
      upstream = await send();
    }
  } catch {
    return json(502, "upstream_unavailable", "The Booking service is not answering. Try again in a moment.");
  }
  return passThrough(upstream, viewCookie, rotated as StaffTokens | null, rt);
}

/** AA-1157: is this 409 body the API's end of the view? */
function endsView(payload: ArrayBuffer): boolean {
  try {
    return isViewEnded(409, JSON.parse(new TextDecoder().decode(payload)));
  } catch {
    return false;
  }
}

export const GET = handler;
export const POST = handler;
export const PUT = handler;
export const PATCH = handler;
export const DELETE = handler;
