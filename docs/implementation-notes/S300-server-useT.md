# S300 Sentry: rate sheet review page called useT from the server (AA-1128 follow-up)

Sentry (project aa-booking-admin, 2026-12-01 02:26 UTC) raised two issues for one request:
`GET /suppliers/rate-sheets/[id]` "Attempted to call useT() from the server but useT is on the client", and the same
render as "An error occurred in the Server Components render" for `/suppliers/rate-sheets/any`.

## Root cause

- `app/(staff)/suppliers/rate-sheets/[id]/page.tsx` is a Server Component (no "use client", exports `metadata`). #280
  (AA-1128, 2026-11-19, Vietnamese for the supply pages) made it call `useT(MSG)`. `useT` lives in
  `ui/core/useI18n.ts`, a "use client" module, so every request for this route answered 500, whatever the id.
- `ui/booking/WaveFrame.tsx` (no "use client") also calls `useT` and `useTx`; the rate sheet page is its only user, so
  it ran on the server too.
- `any` is not a link in the app: nothing links to the placeholder page. The S300 UI/UX audit crawler filled the
  `[id]` segment with `any` (root `docs/audits/2026-12-01-S300-uiux-advisory/full/pages/booking-admin--b4-supply.axe.json`,
  `rate-sheet__1440__light`: `500 GET /suppliers/rate-sheets/any`). Both Sentry issues are that one request.
- Neither tsc nor `next build` catches this: Next only rejects React's own hooks (useState, ...) in a Server Component
  at build time; a hook exported by one of our client modules fails at request time. The visual run excluded the
  route ("no layout-mock fixture for rate sheets"), so no per-PR run opened it.

## Decisions

- **Server shell + client view**, the pattern `services/[id]` already uses: `page.tsx` keeps `metadata` and renders
  `suppliers/_parts/RateSheetReviewView.tsx` ("use client", calls `useT`). The messages file moved next to the view
  (`_parts/RateSheetReviewView.messages.ts`) and the phrasebook import in `ui/local/phrases/supply.ts` follows.
  No server-side translation helper exists in Booking (the language is a client provider read from the `bk_lang`
  cookie); `app/layout.tsx` only reads the cookie for `<html lang>`.
- **WaveFrame is now "use client"**: it calls client hooks; its props are plain strings, so a server page can render it.
- **No 404 for `any`.** The placeholder reads no rate sheet and no rate sheet id format exists yet (no read endpoint),
  so any id renders the same "Coming in wave 2" frame with 200. A 404 rule would invent an id format; it belongs with
  the wave-2 page that reads the sheet.
- **Guard `lib/serverClientHooks.test.mjs`** (in `npm run test:unit`): walks the import graph from every server entry
  under `app/` (page, layout, template, not-found, default, loading without "use client"), stops at "use client"
  modules, and fails when a server-side module imports any `use[A-Z]…` binding (React's `useId` allowed). It names the
  file and hook. On the unfixed tree it reported exactly page.tsx (useT) and WaveFrame.tsx (useT, useTx).
- **Visual run opens the page** (`e2e/visual/pages.ts`, slug `rate-sheet`, path `/suppliers/rate-sheets/RS-000001`);
  the exclusion reason was wrong: the placeholder fetches nothing.

## Changed

- Same guard run once (not committed) against AA-Partner `web/` (97 server entries) and AA-CIS-App `frontend/`
  origin/main: no server module imports a client hook. No change there.

## Tradeoffs

- The guard reads imports with a regex, not a TypeScript parser: no new dependency and fast; it may miss an exotic
  import form (dynamic `import()`), and it flags any `use…` import on the server side, including a hook only passed
  along and never called (none today). A server-only hook would need an allow-list entry.

## Should know

- Barrel imports (`@/ui`) are followed through `ui/index.ts` re-exports, so a hook reached by a barrel from a server
  file is caught as an import of `ui/index.ts` only if the server file names the hook; re-exported names are not
  flagged on their own (the barrel itself is not a server component).
