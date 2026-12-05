# AA-1201 — Web Vitals: Booking staff admin wiring (lane l13-web-vitals-apps, S305)

The kit reporter and the CIS side (public ingest `POST /content/web-vitals/v1/samples`, table CIS 522, admin page
Platform › Web Vitals) live in AA-CIS-App and are live; the kit core (`ui/core/webVitals.ts`,
`ui/core/WebVitalsReporter.tsx`) came in with the Kit Sync PR of today. This PR only wires the Booking staff admin to
them, the same way the CIS admin is wired. It restarts the S304 lane l9 branch from the current main (that branch was
written before the Kit Sync and never merged).

## Decisions

- The root layout mounts the kit `WebVitalsReporter` once, on `/api/web-vitals`, a server route of this app (app id
  `booking`). The browser never calls CIS, so the CSP needs nothing new (`connect-src 'self'` covers the report).
- The route logic lives in `lib/webVitalsForward.ts` (`handleWebVitals`), with the kit module and `lib/sameOrigin.ts`
  passed in, so `node --test` runs it with the real kit and origin check (the Booking unit runner has no TS path
  aliases; the file has type imports only). `app/api/web-vitals/route.ts` is three lines of wiring.
- The handler refuses a request from another site (`isSameOrigin`, strict) with 403, like the CIS admin route; every
  other case answers 204 (`Cache-Control: no-store`): an oversized body (declared `Content-Length` or text over the kit
  `FORWARD_MAX_BYTES`), a body that is not a report object, CIS answering 4xx/5xx or being unreachable (3 s timeout,
  one warning line). A dropped report must never be a console error of a page (the UI smokes count them).
- It forwards through the kit `forwardBody()` with app `booking`, this site's public origin (`requestOrigin`, which
  reads `Host` behind the ALB) and `GIT_SHA` (the image build arg), to the CIS ingest under `CIS_API_URL` (new helper
  `cisApiUrl()` in `lib/config.ts`; the staff web task already sets `CIS_API_URL`, Dev default the live CIS API), with
  header `X-Web-Vitals-App: booking`.
- No session, cookie or secret: the ingest is public; CIS checks origin, size, shape and rate.

## Changed

- Nothing against the issue. S304 l9 tested the route by reading its source with regexes; it now has behaviour tests.

## Tradeoffs

- No limit in this route: every limit is a CIS setting (`cis.web_vitals.*`, per caller address and app, global per
  minute, body bytes). One noisy visitor can only cost this app some reports in that minute.
- The handler takes the kit and the origin check as parameters (a little ceremony) instead of a test-only loader.

## Should know

- The staff host is a sub-domain of `lumiguides.it.com`, which the default of the CIS setting
  `cis.web_vitals.allowed_origin_hosts` already allows; no setting change is needed on Dev.
- Test: `frontend/lib/webVitalsForward.test.mjs` (`npm run test:unit`).
- Live check after deploy: browse 5-10 staff pages, then the CIS page Platform › Web Vitals (or
  `GET /api/admin/platform/web-vitals?days=1` on the CIS admin) lists app `booking` with samples.
