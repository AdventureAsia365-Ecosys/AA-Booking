// lib/webVitalsForward.test.mjs — AA-1201 (S305): the Booking staff admin's Web Vitals route (lib/webVitalsForward.ts)
// with the real kit (ui/core/webVitals.ts) and origin check (lib/sameOrigin.ts): 204 always (403 only to another site),
// forwards as "booking" with its own origin and commit and the X-Web-Vitals-App header, drops an oversized body; and the
// wiring (the root layout mounts the kit reporter on the route). Run: npm run test:unit. Host names are invented.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import * as kit from "../ui/core/webVitals.ts";
import * as sameOrigin from "./sameOrigin.ts";
import { handleWebVitals } from "./webVitalsForward.ts";

const SITE = "https://desk.example-staff.test";
const CIS = "https://cis-api.example-staff.test";
const REPORT = {
  nav_id: "0123456789abcdef0123456789abcdef", route: "/bookings", device: "desktop", nav_type: "navigate",
  metrics: [{ name: "LCP", value: 1800, id: "v5-1-1" }],
};

function req(body, headers = { origin: SITE }) {
  const h = new Map(Object.entries({ host: "desk.example-staff.test", "x-forwarded-proto": "https", ...headers })
    .map(([k, v]) => [k.toLowerCase(), v]));
  return { headers: { get: (n) => h.get(n.toLowerCase()) ?? null }, nextUrl: { origin: "https://0.0.0.0:3001" },
    text: async () => body };
}

function setup(answer = () => new Response(null, { status: 202 })) {
  const calls = [];
  const lines = [];
  const deps = {
    kit, origin: sameOrigin, cisApiUrl: CIS, buildSha: "0123ABCD",
    fetchImpl: async (url, init) => {
      calls.push([url, init]);
      return answer();
    },
    warn: (l) => lines.push(l),
  };
  return { calls, lines, deps };
}

test("a same-site report is forwarded as booking with this site's origin and commit, and answered 204", async () => {
  const { calls, deps } = setup();
  const res = await handleWebVitals(req(JSON.stringify({ ...REPORT, app: "crm", origin: "https://zz.test" })), deps);
  assert.equal(res.status, 204);
  assert.equal(res.headers.get("cache-control"), "no-store");
  assert.equal(calls.length, 1);
  const [url, init] = calls[0];
  assert.equal(url, `${CIS}/content/web-vitals/v1/samples`);
  assert.equal(init.method, "POST");
  assert.equal(init.headers["X-Web-Vitals-App"], "booking");
  assert.deepEqual(JSON.parse(init.body), { app: "booking", origin: SITE, build_sha: "0123abcd", ...REPORT });
});

test("a request from another site or with no origin at all is refused 403 and forwards nothing", async () => {
  const { calls, deps } = setup();
  assert.equal((await handleWebVitals(req(JSON.stringify(REPORT), { origin: "https://evil.example.test" }), deps)).status,
    403);
  assert.equal((await handleWebVitals(req(JSON.stringify(REPORT), {}), deps)).status, 403);
  assert.equal(calls.length, 0);
});

test("an oversized, broken or non-object body is answered 204 and forwards nothing", async () => {
  const { calls, deps } = setup();
  const big = "x".repeat(kit.FORWARD_MAX_BYTES + 1);
  assert.equal((await handleWebVitals(req(big), deps)).status, 204);
  assert.equal((await handleWebVitals(req("{}", { origin: SITE, "content-length": String(kit.FORWARD_MAX_BYTES + 1) }),
    deps)).status, 204);
  assert.equal((await handleWebVitals(req("not json"), deps)).status, 204);
  assert.equal((await handleWebVitals(req("[1,2]"), deps)).status, 204);
  assert.equal(calls.length, 0);
});

test("CIS failing or unreachable is still 204 to the browser, with one warning line", async () => {
  const failing = setup(() => new Response(null, { status: 503 }));
  assert.equal((await handleWebVitals(req(JSON.stringify(REPORT)), failing.deps)).status, 204);
  const refused = setup(() => new Response(null, { status: 429 }));
  assert.equal((await handleWebVitals(req(JSON.stringify(REPORT)), refused.deps)).status, 204);
  const down = setup(() => {
    throw new TypeError("fetch failed");
  });
  assert.equal((await handleWebVitals(req(JSON.stringify(REPORT)), down.deps)).status, 204);
  assert.deepEqual([...failing.lines, ...refused.lines, ...down.lines],
    ["web-vitals: CIS ingest answered 503", "web-vitals: CIS ingest unreachable (TypeError)"]);
});

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => readFileSync(join(FRONTEND, p), "utf8");

test("the root layout mounts the kit reporter on /api/web-vitals, whose route uses this handler", () => {
  const layout = read("app/layout.tsx");
  assert.match(layout, /import \{ WebVitalsReporter \} from "@\/ui\/core\/WebVitalsReporter";/);
  assert.equal(layout.match(/<WebVitalsReporter /g)?.length, 1);
  assert.match(layout, /<WebVitalsReporter endpoint="\/api\/web-vitals" \/>/);
  const route = read("app/api/web-vitals/route.ts");
  assert.match(route, /handleWebVitals\(req, \{ kit, origin: sameOrigin, cisApiUrl: cisApiUrl\(\)/);
  assert.doesNotMatch(route, /cookies\(|Authorization/);
});
