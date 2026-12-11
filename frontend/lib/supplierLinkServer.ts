// lib/supplierLinkServer.ts — AA-1411: the server side of the DMC's answer page (server only: the page and the route
// handler). Calls the public Booking routes /booking/supplier-link/v1 with the token in the X-Supplier-Link header, so
// the token never sits in a URL the API logs. A token of the wrong shape is never sent (the page shows "unknown").

import { bookingApiUrl, UPSTREAM_TIMEOUT_MS } from "./config";
import { TOKEN_RE, type LinkPage } from "./supplierLink";

export const LINK_HEADER = "X-Supplier-Link";

/** The kind page for a state reached without asking the API (a malformed token, the API not answering). */
export function restingPage(state: "unknown" | "busy"): LinkPage {
  return {
    state, language: "en", request: null, answer: null, version: "", needs_price_hold: false,
    can_confirm_as_asked: true, currencies: [], result: null,
  };
}

async function call(token: string, path: string, init: RequestInit = {}): Promise<Response | null> {
  try {
    return await fetch(`${bookingApiUrl()}/booking/supplier-link/v1${path}`, {
      ...init,
      cache: "no-store",
      headers: { ...(init.headers as Record<string, string> | undefined), [LINK_HEADER]: token, accept: "application/json" },
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch {
    return null;
  }
}

/** The page of a token (GET). Never throws: an unreachable API reads "busy" (please try again in a minute). */
export async function loadLinkPage(token: string): Promise<LinkPage> {
  if (!TOKEN_RE.test(token)) return restingPage("unknown");
  const res = await call(token, "");
  return res?.ok ? ((await res.json()) as LinkPage) : restingPage("busy");
}

/** Send an answer (POST): the upstream status and body as they are (200 = the page after it, 422 = a bad answer). */
export async function sendLinkAnswer(token: string, body: unknown): Promise<{ status: number; body: unknown }> {
  if (!TOKEN_RE.test(token)) return { status: 200, body: restingPage("unknown") };
  const res = await call(token, "/answer", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res) return { status: 502, body: { detail: "upstream_unavailable", message: "Booking did not answer." } };
  return { status: res.status, body: await res.json().catch(() => ({ detail: "bad_upstream" })) };
}
