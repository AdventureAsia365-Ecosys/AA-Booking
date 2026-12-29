// AA-1054: the session gate of proxy.ts, run on real requests. Only a staff access token of the company sign-in opens a
// page; anything else left in bk_access goes to /login with the session cookies cleared. The cookie of the retired CIS
// login (bk_cis_session) is not read any more.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { NextRequest } from "next/server.js";
import ts from "typescript";
import * as securityHeaders from "./securityHeaders.ts";
import * as session from "./session.ts";

const require = createRequire(import.meta.url);
const LOCAL = {
  "./session": session, "./lib/session": session, "./lib/securityHeaders": securityHeaders, "next/server": require("next/server.js"),
};
/** A module that imports without a file extension (node cannot resolve that), transpiled and run here. */
function load(file) {
  const { outputText } = ts.transpileModule(readFileSync(new URL(file, import.meta.url), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  const mod = { exports: {} };
  new Function("require", "exports", "module", outputText)((id) => LOCAL[id] ?? require(id), mod.exports, mod);
  return mod.exports;
}
const { proxy } = load("../proxy.ts");
const { sessionFacts } = load("./sessionFacts.ts");

const NOW = Math.floor(Date.now() / 1000);
const jwt = (claims) => `${btoa("{}")}.${Buffer.from(JSON.stringify(claims)).toString("base64url")}.x`;
const STAFF = { token_use: "access", client_id: "booking-staff", auth_time: NOW - 60, iat: NOW - 60, exp: NOW + 800 };
const RETIRED = jwt({ iss: "https://cis.test", aud: "booking", iat: NOW, exp: NOW + 800 });

/** Where the proxy sends a request to /cases with these cookies, and which cookies it clears. */
function visit(cookies) {
  const cookie = Object.entries(cookies).map(([k, v]) => `${k}=${v}`).join("; ");
  const res = proxy(new NextRequest("https://booking.test/cases", { headers: cookie ? { cookie } : {} }));
  const to = res.headers.get("location");
  return { to: to && to.replace("https://booking.test", ""), cleared: res.cookies.getAll().filter((c) => c.value === "").map((c) => c.name).sort() };
}

test("a fresh staff token opens the page, an old cookie of the retired login changes nothing", () => {
  assert.deepEqual(visit({ bk_access: jwt(STAFF) }), { to: null, cleared: [] });
  assert.deepEqual(visit({ bk_access: jwt(STAFF), bk_cis_session: RETIRED }), { to: null, cleared: [] });
});

test("an ending staff token is renewed first", () => {
  assert.equal(visit({ bk_access: jwt({ ...STAFF, exp: NOW + 30 }) }).to, "/api/auth/refresh?next=%2Fcases");
});

test("any other token goes to the sign-in page with the session cleared", () => {
  for (const token of [RETIRED, "not-a-token", jwt({ ...STAFF, token_use: "id" }), jwt({ ...STAFF, client_id: "" })]) {
    assert.deepEqual(visit({ bk_access: token }), { to: "/login?next=%2Fcases&reason=expired", cleared: ["bk_access", "bk_staff_rt"] });
  }
});

test("no staff token means sign in, also with the retired cookie alone", () => {
  assert.deepEqual(visit({}), { to: "/login?next=%2Fcases", cleared: [] });
  assert.deepEqual(visit({ bk_cis_session: RETIRED }), { to: "/login?next=%2Fcases", cleared: [] });
});

test("the session facts know the company sign-in only", () => {
  assert.deepEqual(sessionFacts({ access: jwt(STAFF), refresh: `${NOW + 900}~x` }, NOW),
    { kind: "company_email", signed_in_at: NOW - 60, access_expires_at: NOW + 800, session_ends_at: NOW + 900 });
  assert.equal(sessionFacts({ access: RETIRED }, NOW).kind, "none");
});
