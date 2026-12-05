// app/api/web-vitals/route.ts — AA-1201 (S304/S305): the Booking staff admin's Web Vitals server route, the endpoint of
// the kit reporter mounted in app/layout.tsx. What it does (same-site check, 204 always, forward as app "booking" to
// the CIS ingest under CIS_API_URL): lib/webVitalsForward.ts. Outside proxy.ts (its matcher skips /api/).
import { NextRequest } from "next/server";
import { cisApiUrl } from "@/lib/config";
import * as sameOrigin from "@/lib/sameOrigin";
import { handleWebVitals } from "@/lib/webVitalsForward";
import * as kit from "@/ui/core/webVitals";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  return handleWebVitals(req, { kit, origin: sameOrigin, cisApiUrl: cisApiUrl(), buildSha: process.env.GIT_SHA });
}
