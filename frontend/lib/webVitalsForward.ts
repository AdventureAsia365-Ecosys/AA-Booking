// lib/webVitalsForward.ts — AA-1201 (S305): what the Booking staff admin's Web Vitals server route does
// (app/api/web-vitals/route.ts), testable without Next (lib/webVitalsForward.test.mjs). The kit reporter
// (ui/core/WebVitalsReporter.tsx, mounted in app/layout.tsx) sends one report when a page is hidden; this refuses a
// request from another site (lib/sameOrigin.ts, strict: 403), drops a body over the kit cap, adds the app id
// "booking", the public origin of this site and the commit it runs (the browser never picks them; kit forwardBody) and
// posts it to the CIS ingest POST /content/web-vitals/v1/samples with header X-Web-Vitals-App. It answers the browser
// 204 whatever CIS says or when CIS is down: a dropped report must never be a console error of the page. No session,
// no cookie read, no secret: the ingest is public, and CIS checks origin, size, shape and rate itself. The kit and the
// origin check are passed in (the route imports them; node tests import the .ts files), so this file has type
// imports only.
import type * as KitWebVitals from "../ui/core/webVitals";
import type * as SameOrigin from "./sameOrigin";

type Kit = Pick<typeof KitWebVitals, "FORWARD_MAX_BYTES" | "WEB_VITALS_APP_HEADER" | "WEB_VITALS_INGEST_PATH" | "forwardBody">;
type OriginCheck = Pick<typeof SameOrigin, "isSameOrigin" | "requestOrigin">;
type WebVitalsRequest = Parameters<typeof SameOrigin.requestOrigin>[0] & { text(): Promise<string> };

export interface WebVitalsDeps {
  kit: Kit;
  origin: OriginCheck;
  /** The CIS API base URL, no trailing slash (lib/config.ts cisApiUrl). */
  cisApiUrl: string;
  buildSha?: string | null;
  fetchImpl?: typeof fetch;
  warn?: (line: string) => void;
}

const APP = "booking";
const FORWARD_TIMEOUT_MS = 3000; // a report is best effort: never hold a server worker longer

function answer(status: number): Response {
  return new Response(null, { status, headers: { "Cache-Control": "no-store" } });
}

export async function handleWebVitals(req: WebVitalsRequest, deps: WebVitalsDeps): Promise<Response> {
  const { kit, origin } = deps;
  if (!origin.isSameOrigin(req, { strict: true })) return answer(403);
  if (Number(req.headers.get("content-length") ?? "0") > kit.FORWARD_MAX_BYTES) return answer(204);
  const body = kit.forwardBody(await req.text(), { app: APP, origin: origin.requestOrigin(req), buildSha: deps.buildSha });
  if (body === null) return answer(204);
  const warn = deps.warn ?? ((line: string) => console.warn(line));
  try {
    const res = await (deps.fetchImpl ?? fetch)(`${deps.cisApiUrl}${kit.WEB_VITALS_INGEST_PATH}`, {
      method: "POST", body, cache: "no-store", signal: AbortSignal.timeout(FORWARD_TIMEOUT_MS),
      headers: { "Content-Type": "application/json", [kit.WEB_VITALS_APP_HEADER]: APP },
    });
    if (res.status >= 500) warn(`web-vitals: CIS ingest answered ${res.status}`);
  } catch (e) {
    warn(`web-vitals: CIS ingest unreachable (${e instanceof Error ? e.name : "error"})`);
  }
  return answer(204);
}
